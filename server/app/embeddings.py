"""Where the vectors come from: the one place that chooses between the real FastPath and the NumPy simulation.

Today only the NumPy engine is wired to an Event. The Aura Graph Analytics (AGA) engine joins here, with one
AGA session per Event, in its own ticket; until then asking for it is a clear error, never a quiet switch to
the simulation (a rehearsal must never pass for the real FastPath).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from . import fastpath_local
from .config import MODES, settings


class EngineUnavailable(Exception):
    """The configured engine cannot serve an Event right now. The message is an `i18n:` key."""


@dataclass(frozen=True)
class Embedded:
    vectors: dict[str, dict[str, np.ndarray]]  # performance id -> mode -> vector
    knn: dict | None  # engine-provided neighbour candidates, when it has them
    engine: str  # "numpy" | "aga"
    simulated: bool  # True whenever this is not the Neo4j FastPath


def compute(performances: list[dict], report: Callable[[str], None]) -> Embedded:
    if settings.backend == "local":
        return _numpy(performances, report)
    if settings.backend == "aga":
        raise EngineUnavailable("i18n:aga_per_event_pending")
    raise EngineUnavailable("i18n:engine_unknown")


def _numpy(performances: list[dict], report: Callable[[str], None]) -> Embedded:
    vectors: dict[str, dict[str, np.ndarray]] = {}
    for mode in MODES:
        report(f"fastpath_{mode}")
        for pid, vec in fastpath_local.embed_all(performances, settings.fastpath(mode)).items():
            vectors.setdefault(pid, {})[mode] = vec
    report("knn")
    return Embedded(vectors=vectors, knn=None, engine="numpy", simulated=True)
