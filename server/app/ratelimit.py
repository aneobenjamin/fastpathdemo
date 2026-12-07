"""A blunt per-IP limit on the public routes, held in memory.

The server runs as a single instance, so memory is enough. The limit exists to stop a flood from one address,
not to ration people: a whole room often shares one Wi-Fi address (see the defaults in config).
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable

from fastapi import HTTPException, Request

from .config import settings

WINDOW_SECONDS = 60.0
_PRUNE_ABOVE = 5000

_lock = threading.Lock()
_hits: dict[str, deque[float]] = {}
clock: Callable[[], float] = time.monotonic


def reset() -> None:
    with _lock:
        _hits.clear()


def allow(key: str, limit: int) -> float | None:
    """Records a hit. Returns None when allowed, or the seconds to wait when the limit is exceeded."""
    now = clock()
    with _lock:
        if len(_hits) > _PRUNE_ABOVE:
            for stale in [k for k, q in _hits.items() if not q or now - q[-1] > WINDOW_SECONDS]:
                del _hits[stale]
        window = _hits.setdefault(key, deque())
        while window and now - window[0] > WINDOW_SECONDS:
            window.popleft()
        if len(window) >= limit:
            return max(1.0, WINDOW_SECONDS - (now - window[0]))
        window.append(now)
        return None


def _client(request: Request) -> str:
    # Behind Cloud Run the socket peer is Google's front end, the same for everybody.
    if settings.trust_forwarded_for:
        forwarded = request.headers.getlist("x-forwarded-for")
        last = forwarded[-1].split(",")[-1].strip() if forwarded else ""
        if last:
            return last
    return request.client.host if request.client else "unknown"


def _enforce(request: Request, bucket: str, limit: int) -> None:
    wait = allow(f"{bucket}:{_client(request)}", limit)
    if wait is not None:
        raise HTTPException(429, "i18n:rate_limited", headers={"Retry-After": str(int(wait) + 1)})


def limit_writes(request: Request) -> None:
    _enforce(request, "w", settings.rate_limit_writes_per_min)


def limit_reads(request: Request) -> None:
    _enforce(request, "r", settings.rate_limit_reads_per_min)
