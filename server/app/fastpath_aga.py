"""FastPath + KNN for ONE Event, running in that Event's Aura Graph Analytics (AGA) session.

The session itself (create, reuse, repair, cap) lives in `aga_sessions`. This module only projects the Event's
graph into the session, runs FastPath and KNN, and always drops the projection afterwards.
"""

from __future__ import annotations

import logging
import warnings
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

import numpy as np

from . import graph
from .config import MODES, settings

warnings.filterwarnings("ignore", message=".*preview feature.*")
log = logging.getLogger(__name__)

# The documented range is (0, 1]: zero is not accepted, so use the documented default.
KNN_DELTA_THRESHOLD = 0.001

# Both ends of every relationship are filtered by Event. `$eventId` is a query parameter (never pasted into the
# text) and `run` also checks it against the Event code alphabet before it gets here.
PROJECTION_QUERY = """
CALL () {
  MATCH (p:Performance {eventId: $eventId})-[:FIRST_EVENT]->(e:NoteEvent {eventId: $eventId})
  RETURN p AS source, e AS target,
         ['Performance'] AS sourceLabels, ['NoteEvent'] AS targetLabels,
         {obsTime: toFloat(p.obsTime)} AS sourceProps,
         {t: toFloat(e.t), noteCode: e.noteCode} AS targetProps,
         'FIRST_EVENT' AS relType
  UNION ALL
  MATCH (a:NoteEvent {eventId: $eventId})-[:NEXT_EVENT]->(b:NoteEvent {eventId: $eventId})
  RETURN a AS source, b AS target,
         ['NoteEvent'] AS sourceLabels, ['NoteEvent'] AS targetLabels,
         {t: toFloat(a.t), noteCode: a.noteCode} AS sourceProps,
         {t: toFloat(b.t), noteCode: b.noteCode} AS targetProps,
         'NEXT_EVENT' AS relType
}
RETURN gds.graph.project.remote(source, target, {
  sourceNodeLabels: sourceLabels,
  targetNodeLabels: targetLabels,
  sourceNodeProperties: sourceProps,
  targetNodeProperties: targetProps,
  relationshipType: relType
})
"""


def graph_name(event_id: str) -> str:
    if not graph.is_event_id(event_id):
        raise ValueError("invalid event id")
    return f"music-{event_id.lower()}"


def run(
    gds: Any,
    event_id: str,
    node_to_perf: dict[int, str],
    candidates: int,
    on_step: Callable[[str], None],
) -> tuple[dict[str, dict[str, np.ndarray]], dict[str, list[tuple[str, str, float]]]]:
    """Embeddings (performance id -> mode -> vector) and KNN pairs per mode, for the Event's Performances."""
    name = graph_name(event_id)
    on_step("project")
    G = gds.graph.project.cypher(
        name, PROJECTION_QUERY, query_parameters={"eventId": event_id}, overwrite=True
    ).graph
    try:
        return _embed(gds, G, node_to_perf, candidates, on_step)
    finally:
        try:
            gds.graph.drop(G, fail_if_missing=False)
        except Exception as exc:
            # The session may be the very thing that failed; the real error is already on its way up.
            log.warning("Could not drop projection %s: %s", name, type(exc).__name__)


def _embed(gds, G, node_to_perf, candidates, on_step):
    def fast_path(mode: str) -> None:
        params = settings.fastpath(mode)
        gds.fast_path.mutate(
            G,
            base_node_label="Performance",
            event_node_label="NoteEvent",
            mutate_property=f"emb_{mode}",
            embedding_dimension=params.embedding_dimension,
            lookback_horizon=params.lookback_horizon,
            num_time_anchors=params.num_time_anchors,
            event_node_categorical_properties=["noteCode"],
            first_relationship_type="FIRST_EVENT",
            next_relationship_type="NEXT_EVENT",
            event_node_time_property="t",
            base_node_observation_time_property="obsTime",
            smoothing_rate=params.smoothing_rate,
            smoothing_window=params.smoothing_window,
            decay_rate=params.decay_rate,
            random_seed=params.random_seed,
        )

    # Each FastPath job has ~20 s of fixed server-side cost, so both modes run concurrently.
    on_step("fastpath_full")
    with ThreadPoolExecutor(len(MODES)) as pool:
        list(pool.map(fast_path, MODES))
    on_step("fastpath_notes")

    embeddings: dict[str, dict[str, np.ndarray]] = {}
    for mode in MODES:
        df = gds.graph.node_properties.stream(G, [f"emb_{mode}"], node_labels=["Performance"])
        value_col = "propertyValue" if "propertyValue" in df.columns else f"emb_{mode}"
        for node_id, value in zip(df["nodeId"], df[value_col]):
            perf_id = node_to_perf.get(int(node_id))
            if perf_id is not None:
                embeddings.setdefault(perf_id, {})[mode] = np.asarray(value, dtype=float)

    on_step("knn")
    knn: dict[str, list[tuple[str, str, float]]] = {}
    for mode in MODES:
        df = gds.knn.stream(
            G,
            node_properties=f"emb_{mode}",
            node_labels=["Performance"],
            top_k=candidates,
            sample_rate=1.0,
            delta_threshold=KNN_DELTA_THRESHOLD,
            random_seed=42,
            concurrency=1,
        )
        knn[mode] = [
            (node_to_perf[int(a)], node_to_perf[int(b)], float(s))
            for a, b, s in zip(df["node1"], df["node2"], df["similarity"])
            if int(a) in node_to_perf and int(b) in node_to_perf
        ]
    return embeddings, knn
