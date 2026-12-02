"""Routes only the Presenter of an Event may call (the Presenter code travels in `X-Presenter-Code`)."""

from __future__ import annotations

from fastapi import HTTPException
from pydantic import BaseModel, Field

from . import runs, stage
from .policy import PolicyRouter

router = PolicyRouter(prefix="/api/events/{code}")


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
    try:
        return stage.seed(code, body.perArchetype)
    except stage.TooManyPerformances:
        raise HTTPException(409, "i18n:event_full")


class ResetBody(BaseModel):
    keepBots: bool = True


@router.post("/reset", policy="presenter")
def reset(code: str, body: ResetBody) -> dict:
    return stage.reset(code, body.keepBots)


@router.post("/run", policy="presenter")
def run(code: str) -> dict:
    """Starts a FastPath run for this Event. One at a time per Event."""
    try:
        return runs.start(code)
    except runs.RunInProgress:
        raise HTTPException(409, "i18n:run_in_progress")
    except runs.EventNotFound:
        raise HTTPException(404, "i18n:event_not_found")


@router.get("/job", policy="presenter")
def job(code: str) -> dict:
    return runs.get(code.upper())
