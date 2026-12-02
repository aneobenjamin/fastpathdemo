"""Routes about an Event itself: create it, read its public state, and let the Presenter prove the code."""

from __future__ import annotations

from fastapi import Depends, HTTPException, Response
from pydantic import BaseModel, Field

from . import events, lifecycle
from .policy import PolicyRouter
from .ratelimit import limit_writes

router = PolicyRouter(prefix="/api/events")


class CreateEventBody(BaseModel):
    title: str = Field(min_length=1, max_length=200)


@router.post("", policy="public", status_code=201, dependencies=[Depends(limit_writes), Depends(events.creation_gate), Depends(events.creation_quota)])
def create_event(body: CreateEventBody, response: Response) -> dict:
    # The Presenter code leaves the server once, in this response. Never let a cache keep it.
    response.headers["Cache-Control"] = "no-store"
    # Expired Events are deleted here, a few at a time. It never stops the creation.
    lifecycle.cleanup_expired()
    try:
        created = events.create(body.title)
    except ValueError:
        raise HTTPException(422, "i18n:event_title_empty")
    return {"eventCode": created.code, "presenterCode": created.presenter_code, "title": created.title}


@router.get("/{code}", policy="public")
def get_event(code: str) -> dict:
    event = events.get_public(code)
    if event is None:
        raise HTTPException(404, "i18n:event_not_found")
    return event


@router.post("/{code}/verify", policy="presenter")
def verify(code: str, response: Response) -> dict:
    """The Presenter opens the Event: the code is correct, so this counts as activity."""
    response.headers["Cache-Control"] = "no-store"
    events.touch(code)
    event = events.get_public(code)
    if event is None:
        raise HTTPException(404, "i18n:event_not_found")
    return event


@router.post("/{code}/close", policy="presenter")
def close(code: str) -> dict:
    """Closes the Event: no new Performances, and its AGA session ends. Results and Performances stay."""
    try:
        lifecycle.close(code)
    except lifecycle.RunActive:
        raise HTTPException(409, "i18n:run_in_progress")
    except lifecycle.EventMissing:
        raise HTTPException(404, "i18n:event_not_found")
    return {"status": "closed"}


@router.post("/{code}/reopen", policy="presenter")
def reopen(code: str) -> dict:
    """Opens a closed Event again (it keeps everything it had) and counts as activity."""
    try:
        lifecycle.reopen(code)
    except lifecycle.EventMissing:
        raise HTTPException(404, "i18n:event_not_found")
    return {"status": "open"}
