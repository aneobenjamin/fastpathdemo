"""The AI layer of one Event: ask, explain and compose. Only its Presenter calls these, and every answer comes from that Event."""

from __future__ import annotations

from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field

from . import ask as ask_module
from . import graph, lifecycle, llm, pipeline
from .config import settings
from .policy import PolicyRouter

router = PolicyRouter(prefix="/api/events/{code}")

Mode = Literal["full", "notes"]
Lang = Literal["pt", "en"]


def _scope(code: str) -> graph.EventScope:
    # The presenter policy has already proved `code` is a real Event of this Presenter.
    return graph.EventScope(code.upper())


def _budget(scope: graph.EventScope) -> llm.Budget:
    return llm.Budget(scope, settings.max_llm_calls_per_event)


def _answer(result: dict, budget: llm.Budget) -> dict:
    """`llmLimited` tells the Stage the Event ran out of model calls and this text is the rule-based one."""
    return {**result, "llmLimited": budget.exhausted}


class AskBody(BaseModel):
    question: str = Field(min_length=1, max_length=300)
    lang: Lang = "pt"


@router.post("/ask", policy="presenter")
def ask(code: str, body: AskBody) -> dict:
    scope = _scope(code)
    budget = _budget(scope)
    return _answer(ask_module.ask(scope, body.question.strip(), body.lang, budget), budget)


@router.get("/ask/suggestions", policy="presenter")
def suggestions(code: str, lang: Lang = "pt") -> list[str]:
    return ask_module.suggestions(lang)


class ExplainBody(BaseModel):
    a: str = Field(max_length=64)
    b: str = Field(max_length=64)
    mode: Mode = "full"
    lang: Lang = "pt"


@router.post("/explain", policy="presenter")
def explain(code: str, body: ExplainBody) -> dict:
    scope = _scope(code)
    budget = _budget(scope)
    try:
        return _answer(pipeline.explain(scope, body.a, body.b, body.mode, body.lang, budget), budget)
    except pipeline.NotFound as exc:
        raise HTTPException(404 if "not_found" in str(exc) else 400, str(exc))


class ComposeBody(BaseModel):
    tribeId: str = Field(max_length=64)


@router.post("/compose", policy="presenter")
def compose(code: str, body: ComposeBody) -> dict:
    """Composes a melody for a Tribe and places it among the Event's. It adds a Performance, so a closed or full Event refuses."""
    try:
        lifecycle.require_open(code)
    except lifecycle.EventMissing:
        raise HTTPException(404, "i18n:event_not_found")
    except lifecycle.EventClosed:
        raise HTTPException(409, "i18n:event_closed")
    scope = _scope(code)
    if scope.performance_count() >= settings.max_performances_per_event:
        raise HTTPException(409, "i18n:event_full")
    budget = _budget(scope)
    try:
        return _answer(pipeline.compose(scope, body.tribeId, budget), budget)
    except pipeline.NotFound as exc:
        raise HTTPException(404 if "not_found" in str(exc) else 400, str(exc))
