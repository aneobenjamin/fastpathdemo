"""Routes only the Presenter of an Event may call (the Presenter code travels in `X-Presenter-Code`)."""

from __future__ import annotations

from fastapi import HTTPException
from pydantic import BaseModel, Field

from . import aga_sessions, lifecycle, runs, stage
from .config import settings
from .policy import PolicyRouter

router = PolicyRouter(prefix="/api/events/{code}")


def _open(code: str) -> None:
    """A closed Event does not seed, run or warm up (reopen it first); the Presenter still reads it."""
    try:
        lifecycle.require_open(code)
    except lifecycle.EventMissing:
        raise HTTPException(404, "i18n:event_not_found")
    except lifecycle.EventClosed:
        raise HTTPException(409, "i18n:event_closed")


@router.get("/lobby", policy="presenter")
def lobby(code: str) -> dict:
    return stage.lobby(code)


@router.get("/state", policy="presenter")
def state(code: str) -> dict:
    return stage.state(code)


class SeedBody(BaseModel):
    perArchetype: int = Field(default=6, ge=1, le=stage.MAX_ECHOES_PER_ARCHETYPE)


@router.post("/seed", policy="presenter")
def seed(code: str, body: SeedBody) -> dict:
    _open(code)
    try:
        return stage.seed(code, body.perArchetype)
    except stage.TooManyPerformances:
        raise HTTPException(409, "i18n:event_full")


class ResetBody(BaseModel):
    keepBots: bool = True


@router.post("/reset", policy="presenter")
def reset(code: str, body: ResetBody) -> dict:
    _open(code)
    return stage.reset(code, body.keepBots)


@router.post("/run", policy="presenter")
def run(code: str) -> dict:
    """Starts a FastPath run for this Event. One at a time per Event."""
    _open(code)
    try:
        return runs.start(code)
    except runs.RunInProgress:
        raise HTTPException(409, "i18n:run_in_progress")
    except runs.EventNotFound:
        raise HTTPException(404, "i18n:event_not_found")


@router.get("/job", policy="presenter")
def job(code: str) -> dict:
    return runs.get(code.upper())


def _known(code: str) -> str:
    """The Event code the way the registries key it (the presenter policy has already proved it is a real Event)."""
    return code.upper()


@router.get("/session", policy="presenter")
def session(code: str) -> dict:
    return aga_sessions.sessions.snapshot(_known(code))


@router.post("/session/warmup", policy="presenter")
def warmup(code: str) -> dict:
    """Starts this Event's AGA session in the background, so the first run does not wait for it."""
    code = _known(code)
    _open(code)
    if settings.backend != "aga":
        return {"status": "not-used"}
    if not aga_sessions.sessions.configured:
        raise HTTPException(409, "i18n:aura_not_configured")
    return {"status": aga_sessions.sessions.warmup(code)}


@router.delete("/session", policy="presenter")
def end_session(code: str) -> dict:
    """Ends this Event's AGA session now (it is billed while it lives)."""
    return {"deleted": aga_sessions.sessions.release(_known(code))}
