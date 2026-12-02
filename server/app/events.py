"""Event lifecycle: codes, creation and Presenter verification.

An Event has two codes:
- the Event code (8 characters), carried by the QR code; it is also the `eventId` that scopes every query;
- the Presenter code (3 groups of 4), shown once at creation; only a salted hash of it is stored.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import unicodedata
from dataclasses import dataclass

from fastapi import HTTPException, Request

from . import graph
from .config import settings
from .graph import EVENT_ID_ALPHABET, EVENT_ID_LENGTH, EventScope

PRESENTER_GROUPS = 3
PRESENTER_GROUP_LENGTH = 4
MAX_TITLE_LENGTH = 80
_ID_ATTEMPTS = 8

# scrypt: slow on purpose, so a leaked hash cannot be brute-forced. The code has ~60 bits on top of that.
_SCRYPT = {"n": 2**14, "r": 8, "p": 1, "maxmem": 64 * 1024 * 1024, "dklen": 32}
# Compared against when the Event does not exist, so that "no such Event" and "wrong code" cost the same.
_DUMMY_SALT = bytes(16)


@dataclass(frozen=True)
class CreatedEvent:
    code: str
    presenter_code: str
    title: str


def new_event_code() -> str:
    return "".join(secrets.choice(EVENT_ID_ALPHABET) for _ in range(EVENT_ID_LENGTH))


def new_presenter_code() -> str:
    groups = ("".join(secrets.choice(EVENT_ID_ALPHABET) for _ in range(PRESENTER_GROUP_LENGTH)) for _ in range(PRESENTER_GROUPS))
    return "-".join(groups)


def normalize_event_code(raw: object) -> str | None:
    """Uppercases and trims; returns None when it cannot be an Event code."""
    if not isinstance(raw, str):
        return None
    code = raw.strip().upper()
    return code if graph.is_event_id(code) else None


def normalize_presenter_code(raw: object) -> str | None:
    """Accepts the code with or without dashes and spaces, in any case; returns the canonical form."""
    if not isinstance(raw, str):
        return None
    flat = re.sub(r"[\s-]", "", raw).upper()
    size = PRESENTER_GROUPS * PRESENTER_GROUP_LENGTH
    if len(flat) != size or any(ch not in EVENT_ID_ALPHABET for ch in flat):
        return None
    return "-".join(flat[i : i + PRESENTER_GROUP_LENGTH] for i in range(0, size, PRESENTER_GROUP_LENGTH))


def clean_title(raw: str) -> str:
    """Single line, no control characters, at most MAX_TITLE_LENGTH characters."""
    text = "".join(ch for ch in raw if unicodedata.category(ch)[0] != "C" or ch in "\t\n ")
    return re.sub(r"\s+", " ", text).strip()[:MAX_TITLE_LENGTH]


def _hash(code: str, salt: bytes) -> bytes:
    return hashlib.scrypt(code.encode(), salt=salt, **_SCRYPT)


def hash_presenter_code(code: str) -> str:
    salt = secrets.token_bytes(16)
    return f"scrypt${salt.hex()}${_hash(code, salt).hex()}"


def _matches(code: str, stored: str | None) -> bool:
    if not stored:
        _hash(code, _DUMMY_SALT)
        return False
    try:
        _, salt_hex, digest_hex = stored.split("$")
        expected = bytes.fromhex(digest_hex)
        return hmac.compare_digest(_hash(code, bytes.fromhex(salt_hex)), expected)
    except ValueError:
        return False


def create(title: str) -> CreatedEvent:
    title = clean_title(title)
    if not title:
        raise ValueError("title is empty")
    presenter_code = new_presenter_code()
    presenter_hash = hash_presenter_code(presenter_code)
    for _ in range(_ID_ATTEMPTS):
        code = new_event_code()
        if EventScope(code).create(title, presenter_hash):
            return CreatedEvent(code=code, presenter_code=presenter_code, title=title)
    raise RuntimeError("could not find a free Event code")


def get_public(code: str) -> dict | None:
    """What anybody holding the Event code may see. No Presenter data."""
    event_code = normalize_event_code(code)
    if event_code is None:
        return None
    event = EventScope(event_code).get()
    # An expired Event answers like one that never existed: the response does not say which Events used to exist.
    if event is None or event["expired"]:
        return None
    return {
        "code": event["id"],
        "title": event["title"],
        "status": event["status"],
        "performances": event["performances"],
    }


def verify_presenter(code: str, presenter_code: str | None) -> bool:
    """True only when the Event exists and the Presenter code matches.

    Unknown Event, malformed codes and wrong codes all answer the same, in about the same time.
    """
    event_code = normalize_event_code(code)
    presenter = normalize_presenter_code(presenter_code)
    stored = EventScope(event_code).presenter_hash() if event_code else None
    if presenter is None:
        _matches("", None)
        return False
    return _matches(presenter, stored)


def touch(code: str) -> None:
    """Records activity on the Event (the 90 days of retention count from here)."""
    event_code = normalize_event_code(code)
    if event_code:
        EventScope(event_code).touch()


def creation_gate(request: Request) -> None:
    """The one place that decides who may create an Event. Today it lets everybody in.

    To restrict creation to Neo4j people later (a shared key or a Google login), raise
    HTTPException(403) here. Nothing else changes.
    """
    return None


def creation_quota() -> None:
    """The daily limit on new Events, all Presenters together (MAX_EVENTS_PER_DAY, rolling 24 hours).

    A dependency of its own, next to `creation_gate`: swapping the gate for a login must not drop the limit.
    Two requests at the very same instant can both pass; the per-IP limit keeps that overshoot tiny.
    """
    if graph.events_created_since(24) >= settings.max_events_per_day:
        raise HTTPException(429, "i18n:events_daily_limit")
