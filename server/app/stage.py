"""What the Stage shows and what the Presenter controls, for one Event."""

from __future__ import annotations

import json

from . import bots, events
from .config import settings
from .facts import melody_facts
from .graph import EventScope
from .pipeline import STEPS

MAX_ECHOES_PER_ARCHETYPE = 12


class EventMissing(Exception):
    pass


class TooManyPerformances(Exception):
    pass


def _scope(code: str) -> EventScope:
    event_code = events.normalize_event_code(code)
    if event_code is None:
        raise EventMissing
    return EventScope(event_code)


def idle_job() -> dict:
    """A run per Event arrives with ticket 07; until then no Event has a run in progress."""
    return {"status": "idle", "step": None, "done": [], "steps": [{"id": s, "label": label} for s, label in STEPS]}


def lobby(code: str) -> dict:
    return _scope(code).lobby()


def state(code: str) -> dict:
    scope = _scope(code)
    performances = scope.fetch_performances()
    for p in performances:
        facts = p.pop("factsJson", None)
        p["facts"] = json.loads(facts) if facts else melody_facts(p["notes"])
        p["emb_full"] = [round(v, 4) for v in p["emb_full"]] if p.get("emb_full") else None
    tribes = scope.fetch_tribes()
    for t in tribes:
        t["facts"] = json.loads(t.pop("factsJson", None) or "{}")
    return {
        "performances": performances,
        "tribes": tribes,
        "similar": scope.fetch_similar(),
        "job": idle_job(),
        "hasResults": bool(tribes),
    }


def seed(code: str, per_archetype: int) -> dict:
    """Replaces this Event's Echoes (bot Performances) with a fresh set."""
    scope = _scope(code)
    new = bots.make_bots(per_archetype)
    scope.delete_performances("echoes")
    event = scope.get()
    if event is None:
        raise EventMissing
    if event["performances"] + len(new) > settings.max_performances_per_event:
        raise TooManyPerformances
    for b in new:
        scope.add_performance(b["name"], b["notes"], is_bot=True, archetype=b["archetype"])
    scope.touch()
    return {"bots": len(new)}


def reset(code: str, keep_bots: bool) -> dict:
    scope = _scope(code)
    removed = scope.delete_performances("people" if keep_bots else "all")
    scope.clear_results()
    scope.touch()
    return {"removed": removed}
