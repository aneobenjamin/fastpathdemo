"""The life of an Event: open, closed, reopened, expired.

- Closing refuses new Performances, runs and seeding, and ends the Event's AGA session (it is billed while it lives).
  The Participant still reads their own result. The Performances and the results stay.
- Reopening needs the same codes as any Presenter route and counts as activity.
- An Event nobody touched for EVENT_RETENTION_DAYS (90) is deleted, lazily, when somebody creates another Event.
"""

from __future__ import annotations

import logging

from . import aga_sessions, events, graph, runs
from .config import settings
from .graph import EventScope

log = logging.getLogger(__name__)


class EventMissing(Exception):
    pass


class EventClosed(Exception):
    pass


class RunActive(Exception):
    """A run is in progress; closing now would pull its AGA session from under it."""


def _scope(code: str) -> EventScope:
    event_code = events.normalize_event_code(code)
    if event_code is None:
        raise EventMissing
    return EventScope(event_code)


def require_open(code: str) -> None:
    """For what only makes sense while the Event is open (running, seeding, warming up)."""
    event = _scope(code).get()
    if event is None or event["expired"]:
        raise EventMissing
    if event["status"] != "open":
        raise EventClosed


def close(code: str) -> None:
    scope = _scope(code)
    if runs.get(scope.event_id)["status"] == "running":
        raise RunActive
    if not scope.set_status("closed"):
        raise EventMissing
    aga_sessions.sessions.release(scope.event_id)
    runs.forget(scope.event_id)


def reopen(code: str) -> None:
    if not _scope(code).set_status("open"):
        raise EventMissing


def cleanup_expired() -> int:
    """Deletes the Events that expired (a few per call, in small transactions). Returns how many it deleted.

    Meant to run when an Event is created; it must never stop that: a failure is logged and the next call retries.
    """
    try:
        ids = graph.expired_event_ids(settings.event_retention_days, settings.purge_max_events)
        for event_id in ids:
            aga_sessions.sessions.release(event_id)
            runs.forget(event_id)
            EventScope(event_id).purge(settings.purge_batch_size)
            log.info("Event %s expired and was deleted", event_id)
        return len(ids)
    except Exception:
        log.exception("Cleaning up expired Events failed")
        return 0
