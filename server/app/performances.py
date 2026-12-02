"""What a Participant sends: one Performance, checked before it touches the graph."""

from __future__ import annotations

import math
import re
import unicodedata

from pydantic import BaseModel, Field, field_validator, model_validator

from . import events
from .config import (
    MAX_DURATION_MS,
    MAX_NAME_LENGTH,
    MAX_NOTES,
    MIN_NAME_LENGTH,
    MIN_NOTES,
    NOTE_CODES,
    settings,
)
from .graph import EventScope
from .lifecycle import EventClosed  # noqa: F401  (routes_performances reads it from here)


class EventFull(Exception):
    pass


class EventMissing(Exception):
    pass


def clean_name(raw: str) -> str:
    """One line, no control or invisible characters (including right-to-left overrides), bounded."""
    text = "".join(ch for ch in raw if unicodedata.category(ch)[0] != "C" or ch == " ")
    return re.sub(r"\s+", " ", text).strip()[:MAX_NAME_LENGTH]


class NoteIn(BaseModel):
    t: float = Field(ge=0, lt=MAX_DURATION_MS, allow_inf_nan=False)
    code: int = Field(ge=NOTE_CODES.start, lt=NOTE_CODES.stop)


class PerformanceIn(BaseModel):
    name: str = Field(max_length=200)
    notes: list[NoteIn] = Field(min_length=MIN_NOTES, max_length=MAX_NOTES)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        cleaned = clean_name(value)
        if len(cleaned) < MIN_NAME_LENGTH:
            raise ValueError("name too short")
        return cleaned

    @model_validator(mode="after")
    def _increasing(self) -> PerformanceIn:
        times = [n.t for n in self.notes]
        if any(b < a or math.isnan(b) for a, b in zip(times, times[1:])):
            raise ValueError("note times must not go backwards")
        return self


def submit(code: str, body: PerformanceIn) -> str:
    """Stores the Performance in the Event and returns its id (generated here, never by the caller)."""
    event = events.get_public(code)
    if event is None:
        raise EventMissing
    if event["status"] != "open":
        raise EventClosed
    if event["performances"] >= settings.max_performances_per_event:
        raise EventFull
    notes = [{"t": n.t, "code": n.code} for n in body.notes]
    perf_id = EventScope(event["code"]).add_performance(body.name, notes)
    if perf_id is None:
        raise EventMissing
    return perf_id


def my_result(code: str, performance_id: str) -> dict | None:
    event_code = events.normalize_event_code(code)
    if event_code is None or len(performance_id) > 64:
        return None
    return EventScope(event_code).my_result(performance_id)
