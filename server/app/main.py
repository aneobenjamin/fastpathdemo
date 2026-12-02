from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager
from dataclasses import asdict

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from . import ask as ask_module
from . import graph, llm, pipeline
from .config import Settings, configure, load_settings, settings
from .fastpath_aga import aga
from .policy import PolicyRouter, include
from .routes_events import router as events_router
from .routes_performances import router as performances_router
from .routes_presenter import router as presenter_router

# The old global routes. Each one leaves this router (and the `legacy` policy) when it becomes Event-aware.
router = PolicyRouter()


@router.get("/api/health", policy="legacy")
def health() -> dict:
    try:
        graph.run("RETURN 1")
        neo4j_ok = True
    except Exception:
        neo4j_ok = False
    return {
        "neo4j": neo4j_ok,
        "backend": settings.backend,
        "agaConfigured": aga.configured,
        "session": aga.refresh_status() if settings.backend == "aga" and aga.configured else aga.status,
        "llm": llm.enabled(),
        "model": settings.openai_model if llm.enabled() else None,
        "fastpath": asdict(settings.fastpath("full")),
    }


@router.post("/api/session/warmup", policy="legacy")
def warmup() -> dict:
    if settings.backend != "aga":
        return {"session": "not-used"}
    # aga.session() confirms a cached session with the Aura API and recreates it when it is gone.
    if aga.status != "starting":
        threading.Thread(target=aga.session, daemon=True).start()
    return {"session": aga.status}


@router.delete("/api/session", policy="legacy")
def delete_session() -> dict:
    return {"deleted": aga.delete_session()}


@router.post("/api/run", policy="legacy")
def run() -> dict:
    return pipeline.start_job()


@router.get("/api/job", policy="legacy")
def job() -> dict:
    return pipeline.job


class ExplainBody(BaseModel):
    a: str
    b: str
    mode: str = "full"
    lang: str = "pt"


@router.post("/api/explain", policy="legacy")
def explain(body: ExplainBody) -> dict:
    try:
        return pipeline.explain(body.a, body.b, body.mode, body.lang)
    except KeyError:
        raise HTTPException(404, "i18n:performance_not_found")


class ComposeBody(BaseModel):
    tribeId: str


@router.post("/api/compose", policy="legacy")
def compose(body: ComposeBody) -> dict:
    try:
        return pipeline.compose(body.tribeId)
    except RuntimeError as exc:
        raise HTTPException(400, str(exc))


class AskBody(BaseModel):
    question: str
    lang: str = "pt"


@router.post("/api/ask", policy="legacy")
def ask(body: AskBody) -> dict:
    return ask_module.ask(body.question, body.lang)


@router.get("/api/ask/suggestions", policy="legacy")
def suggestions(lang: str = "pt") -> list[str]:
    return ask_module.suggestions(lang)


@asynccontextmanager
async def _lifespan(_: FastAPI):
    try:
        graph.ensure_schema()
    except Exception as exc:
        logging.warning("Neo4j indisponível no startup: %s", exc)
    yield
    graph.close()


def create_app(config: Settings | None = None) -> FastAPI:
    """Builds the API. The settings are read here, once, and injected; nothing is read at import time.

    Tests pass their own `Settings`. Production runs `uvicorn app.main:create_app --factory`.
    """
    logging.basicConfig(level=logging.INFO)
    graph.close()
    llm.reset()
    configure(config if config is not None else load_settings())

    app = FastAPI(title="FastPath Music", lifespan=_lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins), allow_methods=["*"], allow_headers=["*"])

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request: Request, exc: RequestValidationError):
        # The default answer echoes the rejected value, which breaks on NaN and returns user text. Say where, not what.
        problems = [{"where": ".".join(str(part) for part in e["loc"][1:]), "type": e["type"]} for e in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": "i18n:invalid_input", "problems": problems})

    @app.middleware("http")
    async def private_network_access(request: Request, call_next):
        # Lets the GitHub Pages stage (https) call this server on localhost.
        response = await call_next(request)
        response.headers["Access-Control-Allow-Private-Network"] = "true"
        return response

    include(app, events_router)
    include(app, performances_router)
    include(app, presenter_router)
    include(app, router)
    return app
