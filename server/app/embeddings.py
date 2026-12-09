"""Where the vectors come from: the one place that chooses between the real FastPath and the NumPy simulation.

Two engines: the real FastPath in the Event's own Aura Graph Analytics (AGA) session, and the NumPy
simulation. A failure of the AGA engine is a clear error, never a quiet switch to the simulation (a rehearsal
must never pass for the real FastPath).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from . import aga_sessions, fastpath_aga, fastpath_local
from .config import MODES, settings
from .graph import EventScope

log = logging.getLogger(__name__)


class EngineUnavailable(Exception):
    """The configured engine cannot serve an Event right now. The message is an `i18n:` key."""


@dataclass(frozen=True)
class Embedded:
    vectors: dict[str, dict[str, np.ndarray]]  # performance id -> mode -> vector
    knn: dict | None  # engine-provided neighbour candidates, when it has them
    engine: str  # "numpy" | "aga"
    simulated: bool  # True whenever this is not the Neo4j FastPath


def compute(scope: EventScope, performances: list[dict], report: Callable[[str], None]) -> Embedded:
    if settings.backend == "local":
        return _numpy(performances, report)
    if settings.backend == "aga":
        return _aga(scope, {p["id"] for p in performances}, report)
    raise EngineUnavailable("i18n:engine_unknown")


def _aga(scope: EventScope, perf_ids: set[str], report: Callable[[str], None]) -> Embedded:
    from graphdatascience.session import SessionStatusError

    sessions = aga_sessions.sessions
    # The projection reads the Event again a few seconds later. A Performance saved in between (an Echo still
    # being added, a late Participant) stays out of this run's vectors and KNN pairs and joins the next run.
    node_to_perf = {node: pid for node, pid in scope.node_id_map().items() if pid in perf_ids}
    try:
        for attempt in (1, 2):
            try:
                with sessions.lease(scope.event_id) as gds:
                    vectors, knn = fastpath_aga.run(gds, scope.event_id, node_to_perf, settings.knn_candidates, report)
                return Embedded(vectors=vectors, knn=knn, engine="aga", simulated=False)
            except SessionStatusError:
                if attempt == 2:
                    raise
                log.warning("AGA session of Event %s became unavailable during the run; recreating it", scope.event_id)
                sessions.discard(scope.event_id)
    except Exception as exc:
        key = aga_sessions.error_key(exc)
        if not isinstance(exc, aga_sessions.AgaError):
            log.error("AGA run of Event %s failed (%s): %s", scope.event_id, key, exc, exc_info=True)
        raise EngineUnavailable(key) from exc
    raise AssertionError("unreachable")  # pragma: no cover


def _numpy(performances: list[dict], report: Callable[[str], None]) -> Embedded:
    vectors: dict[str, dict[str, np.ndarray]] = {}
    for mode in MODES:
        report(f"fastpath_{mode}")
        for pid, vec in fastpath_local.embed_all(performances, settings.fastpath(mode)).items():
            vectors.setdefault(pid, {})[mode] = vec
    report("knn")
    return Embedded(vectors=vectors, knn=None, engine="numpy", simulated=True)
