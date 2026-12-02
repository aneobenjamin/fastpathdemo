"""A stand-in for the Aura Graph Analytics client, so CI never reaches Aura (and never pays for a session).

What is real: the projection query runs on the throwaway Neo4j (everything before the `gds.graph.project.remote`
call), so the tests prove which nodes it would send. What is fake: Aura itself, FastPath and KNN.
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from types import SimpleNamespace

import numpy as np
import pandas as pd

from app import graph
from app.fastpath_aga import PROJECTION_QUERY

# Everything before the remote call is plain Cypher; swap the call for the columns it would receive.
_READABLE = PROJECTION_QUERY[: PROJECTION_QUERY.index("RETURN gds.graph.project.remote")] + (
    "RETURN id(source) AS s, id(target) AS t, sourceLabels AS sl, source.eventId AS se, target.eventId AS te"
)


class FakeGds:
    """The client of one session."""

    def __init__(self, aura: "FakeAura", name: str) -> None:
        self.aura, self.name = aura, name
        self.projections: list[dict] = []
        self.dropped: list[str] = []
        self.fast_path_modes: list[str] = []
        self.knn_calls: list[dict] = []
        self.deleted = False
        self._graphs: dict[str, dict] = {}
        self.graph = SimpleNamespace(
            project=SimpleNamespace(cypher=self._project), drop=self._drop, node_properties=SimpleNamespace(stream=self._stream)
        )
        self.fast_path = SimpleNamespace(mutate=self._mutate)
        self.knn = SimpleNamespace(stream=self._knn)

    def delete(self) -> bool:
        self.deleted = True
        self.aura.delete(self.name)
        return True

    def _project(self, name, query, *, query_parameters=None, overwrite=False):
        assert query == PROJECTION_QUERY
        rows = graph.run(_READABLE, **(query_parameters or {}))
        event_ids = {r["se"] for r in rows} | {r["te"] for r in rows}
        performances = sorted({r["s"] for r in rows if "Performance" in r["sl"]})
        projection = {"name": name, "params": dict(query_parameters or {}), "events": event_ids, "performances": performances}
        self.projections.append(projection)
        self._graphs[name] = projection
        return SimpleNamespace(graph=SimpleNamespace(name=name))

    def _drop(self, G, fail_if_missing=True):
        self.dropped.append(G.name)
        self._graphs.pop(G.name, None)

    def _mutate(self, G, **kwargs):
        self.aura.gds_hook(self, "fast_path")
        self.fast_path_modes.append(kwargs["mutate_property"])

    def _stream(self, G, properties, node_labels=None):
        performances = self._graphs[G.name]["performances"]
        prop = properties[0]
        shift = 0.0 if prop.endswith("full") else 1.0
        values = [np.array([i + 1.0, (i % 3) + shift, 0.5]) for i, _ in enumerate(performances)]
        return pd.DataFrame({"nodeId": performances, "propertyValue": values})

    def _knn(self, G, **kwargs):
        self.knn_calls.append(kwargs)
        ids = self._graphs[G.name]["performances"]
        pairs = [(a, b) for a in ids for b in ids if a != b]
        return pd.DataFrame(
            {"node1": [a for a, _ in pairs], "node2": [b for _, b in pairs], "similarity": [0.9] * len(pairs)}
        )


class FakeAura:
    """Plays `GdsSessions`: list / get_or_create / delete, with Aura's asynchronous delete."""

    def __init__(self, delete_polls: int = 2) -> None:
        self.status: dict[str, str] = {}
        self.gds: dict[str, FakeGds] = {}
        self.create_calls: list[dict] = []
        self.delete_calls: list[str] = []
        self.status_at_create: list[str | None] = []
        self.create_failures: list[BaseException] = []
        self.gds_failures: list[BaseException] = []
        self._leaving: dict[str, int] = {}
        self._delete_polls = delete_polls
        self.never_deletes = False
        self.created: dict[str, datetime] = {}
        self.lock = threading.Lock()

    def gds_hook(self, gds: FakeGds, where: str) -> None:
        with self.lock:
            if self.gds_failures:
                raise self.gds_failures.pop(0)

    def list(self):
        with self.lock:
            for name in list(self._leaving):
                self._leaving[name] -= 1
                if self._leaving[name] <= 0 and not self.never_deletes:
                    del self._leaving[name]
                    self.status.pop(name, None)
            return [SimpleNamespace(name=n, status=s.upper(), created_at=self.created.get(n)) for n, s in self.status.items()]

    def get_or_create(self, **kwargs):
        with self.lock:
            self.create_calls.append(kwargs)
            self.status_at_create.append(self.status.get(kwargs["session_name"]))
            if self.create_failures:
                raise self.create_failures.pop(0)
            name = kwargs["session_name"]
            self.status[name] = "ready"
            self.created.setdefault(name, datetime.now(timezone.utc))
            self.gds.setdefault(name, FakeGds(self, name))
            return self.gds[name]

    def delete(self, session_name: str) -> bool:
        with self.lock:
            self.delete_calls.append(session_name)
            if session_name in self.status:
                self.status[session_name] = "deleting"
                self._leaving[session_name] = self._delete_polls
                self.gds.pop(session_name, None)
                return True
            return False

    def expire(self, name: str) -> None:
        """Aura's TTL: the session is simply gone."""
        with self.lock:
            self.status.pop(name, None)
            self.gds.pop(name, None)
