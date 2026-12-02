"""One Aura Graph Analytics (AGA) session per Event: create, reuse, repair, count and release.

An AGA session is billed by the minute while it lives, so this module is also the place that caps how many
exist at once. The session of an Event is named `<GDS_SESSION_NAME>-<event id>`; the prefix is how we tell our
sessions from anyone else's in the same Aura project.

Nothing here ever falls back to the NumPy simulation. A failure is translated by `error_key` into an `i18n:`
key the Stage can show; the raw text (which can carry hostnames) goes to the log, never to the client.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from . import graph
from .config import settings

log = logging.getLogger(__name__)

# A "ready" session is re-checked against the Aura API at most this often.
STATUS_CHECK_SECONDS = 30
# Aura deletes asynchronously (HTTP 202): a session with the same name still exists for a while.
DELETE_WAIT_SECONDS = 180
DELETE_POLL_SECONDS = 3
# Remote states that no longer hold a billable session for us.
_GONE = {"deleted", "deleting", "failed"}
# Text Aura / the client use when the session we hold is not the one the server has (expired, replaced, other config).
_REPAIRABLE_TEXT = ("expired", "not found", "different", "already exists", "does not match", "failed to get or create")


class AgaError(Exception):
    """An AGA failure the Stage can explain. The message is an `i18n:` key."""


class SessionLimitReached(AgaError):
    """MAX_AGA_SESSIONS sessions are already alive for other Events."""


class NotConfigured(AgaError):
    """No Aura API credentials."""


class DeleteTimeout(AgaError):
    """A deleted session never left the Aura list, so we cannot reuse its name."""


def _aura_types():
    from graphdatascience.session import AuraAPICredentials, DbmsConnectionInfo, GdsSessions, SessionMemory

    return AuraAPICredentials, DbmsConnectionInfo, GdsSessions, SessionMemory


def error_key(exc: BaseException) -> str:
    """Maps whatever the client or the Aura API raised to an `i18n:` key. Never returns raw text."""
    if isinstance(exc, AgaError):
        return str(exc)
    # Imported here so that a missing optional client never breaks import of this module.
    from graphdatascience.error.feature_not_enabled import FeatureNotEnabledError
    from graphdatascience.session import SessionStatusError
    from graphdatascience.session.aura_api import AuraApiError

    if isinstance(exc, FeatureNotEnabledError):
        return "i18n:aga_feature_not_enabled"
    if isinstance(exc, SessionStatusError):
        return "i18n:aga_session_failed"
    if isinstance(exc, AuraApiError):
        if exc.status_code in (401, 403):
            return "i18n:aura_credentials_invalid"
        if exc.status_code == 429:
            return "i18n:aura_rate_limited"
        return "i18n:aura_api_error"
    try:
        from graphdatascience.arrow_client.arrow_endpoint_version import UnsupportedArrowEndpointVersion

        if isinstance(exc, UnsupportedArrowEndpointVersion):
            return "i18n:aga_client_outdated"
    except ImportError:  # pragma: no cover - depends on the installed client
        pass
    try:
        import pyarrow
        import pyarrow.flight

        # The server read the request and refused it (wrong parameter, unknown property): a bug in our parameters.
        if isinstance(exc, (pyarrow.ArrowInvalid, pyarrow.flight.FlightServerError)):
            return "i18n:aga_parameter_rejected"
        # The runtime aborted the job: its own validation (for example smoothing_window=0 with smoothing_rate>0) or a crash.
        if isinstance(exc, pyarrow.flight.FlightCancelledError):
            return "i18n:aga_job_aborted"
        if isinstance(exc, (pyarrow.flight.FlightUnavailableError, pyarrow.flight.FlightTimedOutError)):
            return "i18n:aga_unreachable"
    except ImportError:  # pragma: no cover
        pass
    text = str(exc).lower()
    if isinstance(exc, RuntimeError) and any(w in text for w in _REPAIRABLE_TEXT):
        return "i18n:aga_session_expired"
    if isinstance(exc, (ConnectionError, TimeoutError, OSError)):
        return "i18n:aga_unreachable"
    return "i18n:aga_unknown"


def repairable(exc: BaseException) -> bool:
    """True when deleting the session and creating it again can fix what happened."""
    from graphdatascience.session import SessionStatusError
    from graphdatascience.session.aura_api import AuraApiError

    if isinstance(exc, SessionStatusError):
        return True
    if isinstance(exc, AuraApiError):
        return exc.status_code == 409
    return isinstance(exc, (RuntimeError, ValueError)) and any(w in str(exc).lower() for w in _REPAIRABLE_TEXT)


@dataclass
class _Entry:
    gds: Any = None
    status: str = "idle"  # idle | starting | ready | error
    error: str | None = None
    checked_at: float = 0.0
    last_used: float = 0.0
    in_use: int = 0  # runs holding the session right now: the sweeper never ends it under them
    lock: threading.Lock = field(default_factory=threading.Lock)


class AgaSessions:
    def __init__(
        self,
        client_factory: Callable[[], Any] | None = None,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        wall: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self._wall = wall
        self._stop = threading.Event()
        self._injected = client_factory is not None
        self._client_factory = client_factory or self._real_client
        self._client_cache = None
        self._sleep = sleep
        self._clock = clock
        self._entries: dict[str, _Entry] = {}
        self._table = threading.Lock()  # guards `_entries` and slot reservation
        self._checking: set[str] = set()

    # --- plumbing -------------------------------------------------------------------------------

    @property
    def configured(self) -> bool:
        return self._injected or bool(settings.aura_client_id and settings.aura_client_secret)

    @staticmethod
    def _real_client():
        credentials, _, gds_sessions, _ = _aura_types()
        return gds_sessions(
            api_credentials=credentials(settings.aura_client_id, settings.aura_client_secret, settings.aura_project_id)
        )

    def _client(self):
        if not self.configured:
            raise NotConfigured("i18n:aura_not_configured")
        if self._client_cache is None:
            self._client_cache = self._client_factory()
        return self._client_cache

    @staticmethod
    def name_for(event_id: str) -> str:
        # The id ends up in a session name and a graph name: only the Event code alphabet may get there.
        if not graph.is_event_id(event_id):
            raise ValueError("invalid event id")
        return f"{settings.session_name}-{event_id.lower()}"

    def _entry(self, event_id: str) -> _Entry:
        with self._table:
            return self._entries.setdefault(event_id, _Entry())

    def inventory(self) -> dict:
        """What the Aura API lists right now: our sessions (name, status, TTL when it says) and how many are not ours."""
        prefix = f"{settings.session_name}-"
        ours, others = [], 0
        for info in self._client().list():
            if info.name.startswith(prefix):
                ours.append({"name": info.name, "status": info.status.lower(), "ttl": getattr(info, "ttl", None)})
            else:
                others += 1
        return {"ours": ours, "others": others}

    def _remote(self) -> dict[str, str]:
        """Our sessions as the Aura API sees them: name -> lowercase status."""
        prefix = f"{settings.session_name}-"
        return {i.name: i.status.lower() for i in self._client().list() if i.name.startswith(prefix)}

    # --- reading --------------------------------------------------------------------------------

    def status(self, event_id: str) -> str:
        """Last known status. A 'ready' one is re-checked in the background, so callers never wait on Aura."""
        entry = self._entry(event_id)
        stale = self._clock() - entry.checked_at > STATUS_CHECK_SECONDS
        if entry.status == "ready" and stale:
            with self._table:
                start = event_id not in self._checking
                self._checking.add(event_id)
            if start:
                threading.Thread(target=self._background_check, args=(event_id,), daemon=True).start()
        return entry.status

    def snapshot(self, event_id: str) -> dict:
        return {
            "status": self.status(event_id),
            "error": self._entry(event_id).error,
            "active": self.active_count(),
            "limit": settings.max_aga_sessions,
            "ttlMinutes": settings.session_ttl_minutes,
            "maxTotalMinutes": settings.aga_max_total_minutes,
        }

    def active_count(self) -> int:
        """Sessions this process is holding or creating (the remote list is only consulted when reserving)."""
        with self._table:
            return sum(1 for e in self._entries.values() if e.status in ("starting", "ready"))

    def _background_check(self, event_id: str) -> None:
        entry = self._entry(event_id)
        try:
            if not entry.lock.acquire(blocking=False):
                return
            try:
                if entry.gds is not None and not self._alive(event_id, entry):
                    log.warning("AGA session of Event %s is gone (TTL or failure)", event_id)
                    self._forget(entry)
            finally:
                entry.lock.release()
        finally:
            with self._table:
                self._checking.discard(event_id)

    def _alive(self, event_id: str, entry: _Entry) -> bool:
        try:
            alive = self._remote().get(self.name_for(event_id)) == "ready"
        except Exception as exc:
            # The Aura API itself is unreachable: keep the session and let the next call decide.
            log.warning("Could not ask Aura about the session of Event %s: %s", event_id, exc)
            return True
        entry.checked_at = self._clock()
        return alive

    @staticmethod
    def _forget(entry: _Entry) -> None:
        entry.gds = None
        entry.status = "idle"
        entry.error = None

    # --- creating -------------------------------------------------------------------------------

    def get_or_create(self, event_id: str):
        """The GDS client of this Event's session, creating (or repairing) the session when needed."""
        name = self.name_for(event_id)
        entry = self._entry(event_id)
        with entry.lock:
            if entry.gds is not None:
                if self._alive(event_id, entry):
                    entry.last_used = self._clock()
                    return entry.gds
                log.warning("AGA session %s is gone; creating another", name)
                self._forget(entry)
            self._reserve(event_id, entry, name)
            try:
                entry.gds = self._create(name)
            except BaseException as exc:
                entry.status = "error"
                entry.error = error_key(exc)
                raise
            entry.status = "ready"
            entry.error = None
            entry.checked_at = self._clock()
            entry.last_used = entry.checked_at
            return entry.gds

    @contextmanager
    def lease(self, event_id: str) -> Iterator[Any]:
        """The session of this Event for the length of a run. While leased it is never ended by the sweeper."""
        entry = self._entry(event_id)
        with self._table:
            entry.in_use += 1
        try:
            yield self.get_or_create(event_id)
        finally:
            with self._table:
                entry.in_use -= 1
            entry.last_used = self._clock()

    def _reserve(self, event_id: str, entry: _Entry, name: str) -> None:
        """Counts the sessions of other Events and, if there is room, marks this one as starting (atomically)."""
        try:
            remote_names = {n for n, s in self._remote().items() if s not in _GONE}
        except NotConfigured:
            raise
        except Exception as exc:
            log.warning("Could not list Aura sessions to count them (%s); counting local ones only", exc)
            remote_names = set()
        with self._table:
            local_names = {
                self.name_for(eid) for eid, e in self._entries.items() if eid != event_id and e.status in ("starting", "ready")
            }
            others = (remote_names | local_names) - {name}
            if len(others) >= settings.max_aga_sessions:
                raise SessionLimitReached("i18n:aga_limit_reached")
            entry.status = "starting"
            entry.error = None

    def _create(self, name: str):
        _, dbms_connection_info, _, session_memory = _aura_types()
        if not settings.aura_instance_id:
            # Without the AuraDB instance id the client would need a cloud location (a self-managed database).
            raise NotConfigured("i18n:aura_instance_missing")
        conn = dbms_connection_info(
            aura_instance_id=settings.aura_instance_id,
            username=settings.neo4j_user,
            password=settings.neo4j_password,
            database=settings.neo4j_database,
        )
        memory = getattr(session_memory, f"m_{settings.session_memory}", settings.session_memory)

        def get_or_create():
            return self._client().get_or_create(
                session_name=name,
                memory=memory,
                db_connection=conn,
                ttl=timedelta(minutes=settings.session_ttl_minutes),
                arrow_client_options={"call_timeout": settings.arrow_call_timeout},
            )

        try:
            return get_or_create()
        except Exception as exc:
            if not repairable(exc):
                raise
            # A failed or expired session, or one made with other memory/TTL, blocks get_or_create under this name.
            log.warning("AGA session %s cannot be reused (%s); deleting it and creating another", name, type(exc).__name__)
            self._delete_and_wait(name)
            return get_or_create()

    def _delete_and_wait(self, name: str) -> None:
        try:
            self._client().delete(session_name=name)
        except Exception as exc:
            # Already gone (404) is fine; anything else shows up as the wait below timing out.
            log.warning("Deleting AGA session %s: %s", name, type(exc).__name__)
        deadline = self._clock() + DELETE_WAIT_SECONDS
        while True:
            try:
                status = self._remote().get(name)
            except Exception:
                status = None
            if status is None or status == "deleted":
                return
            if self._clock() >= deadline:
                raise DeleteTimeout("i18n:aga_delete_timeout")
            self._sleep(DELETE_POLL_SECONDS)

    # --- using, warming and letting go ----------------------------------------------------------

    def warmup(self, event_id: str) -> str:
        """Starts creating the session in the background (the Presenter does this before the show)."""
        entry = self._entry(event_id)
        if entry.status != "starting":
            threading.Thread(target=self._warm, args=(event_id,), daemon=True).start()
        return entry.status

    def _warm(self, event_id: str) -> None:
        try:
            self.get_or_create(event_id)
        except Exception as exc:
            if not isinstance(exc, AgaError):
                log.error("AGA warmup of Event %s failed: %s", event_id, exc)

    def discard(self, event_id: str) -> None:
        """Forgets the session after the server reported it unhealthy, so the next call starts a new one."""
        entry = self._entry(event_id)
        with entry.lock:
            self._forget(entry)
        try:
            self._delete_and_wait(self.name_for(event_id))
        except AgaError:
            pass

    def release(self, event_id: str) -> bool:
        """Deletes this Event's session even if this process lost track of it (restart, TTL, earlier failure)."""
        name = self.name_for(event_id)
        entry = self._entry(event_id)
        with entry.lock:
            try:
                if entry.gds is not None:
                    return bool(entry.gds.delete())
                if self.configured:
                    return bool(self._client().delete(session_name=name))
                return False
            except Exception as exc:
                log.warning("Could not end the AGA session of Event %s: %s", event_id, exc)
                return False
            finally:
                self._forget(entry)

    # --- cost guard: idle and total time -----------------------------------------------------------

    def sweep(self) -> list[str]:
        """Ends the sessions past their idle time (GDS_SESSION_TTL_MIN) or total time (AGA_MAX_TOTAL_MINUTES).

        Aura also expires idle sessions by itself; this is our own limit, so it holds even if Aura's differs, and it
        is the only thing that enforces the total time. A session being used by a run is left alone until it finishes.
        Returns the Event ids whose session it ended.
        """
        ended: list[str] = []
        prefix = f"{settings.session_name}-"
        total = timedelta(minutes=settings.aga_max_total_minutes)
        try:
            infos = [i for i in self._client().list() if i.name.startswith(prefix) and i.status.lower() not in _GONE]
        except Exception as exc:
            log.warning("Sweep could not list the Aura sessions: %s", type(exc).__name__)
            infos = []
        for info in infos:
            event_id = info.name[len(prefix):].upper()
            created = getattr(info, "created_at", None)
            if not graph.is_event_id(event_id) or created is None:
                continue
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            if self._wall() - created > total and not self._busy(event_id):
                log.warning("AGA session of Event %s passed its total time; ending it", event_id)
                self.release(event_id)
                ended.append(event_id)
        idle = settings.session_ttl_minutes * 60
        with self._table:
            idle_events = [
                eid for eid, e in self._entries.items()
                if e.gds is not None and e.in_use == 0 and self._clock() - e.last_used > idle and eid not in ended
            ]
        for event_id in idle_events:
            log.warning("AGA session of Event %s was idle too long; ending it", event_id)
            self.release(event_id)
            ended.append(event_id)
        return ended

    def _busy(self, event_id: str) -> bool:
        with self._table:
            entry = self._entries.get(event_id)
            return entry is not None and entry.in_use > 0

    def start_janitor(self) -> threading.Thread:
        """Runs `sweep` every AGA_SWEEP_SECONDS until `stop_janitor`."""
        self._stop.clear()

        def loop() -> None:
            while not self._stop.wait(settings.aga_sweep_seconds):
                try:
                    self.sweep()
                except Exception:
                    log.exception("AGA sweep failed")

        thread = threading.Thread(target=loop, daemon=True, name="aga-janitor")
        thread.start()
        return thread

    def stop_janitor(self) -> None:
        self._stop.set()

    def reset(self) -> None:
        """Test hook: forget everything this process knows."""
        with self._table:
            self._entries.clear()
            self._checking.clear()
            self._client_cache = None


sessions = AgaSessions()
