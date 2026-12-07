from __future__ import annotations

import json
import logging
import time

import numpy as np

from . import analytics, fastpath_local, graph, i18n, llm
from .config import DEFAULT_THRESHOLDS, MODE_LABELS, MODES, settings, verdict
from .facts import melody_facts
from .runs import tribe_id

log = logging.getLogger(__name__)

# ---------- explanation ----------

class NotFound(Exception):
    """A Performance or Tribe that is not in this Event. The message is an i18n key."""


def score_thresholds(scope: graph.EventScope, mode: str) -> tuple[dict, dict]:
    """Cut-offs calibrated on this run's KNN output, so 'parecidas' means 'at the level of real neighbours'.

    similar = median score among all top-k neighbour pairs; very = median score of everyone's best neighbour;
    weak = similar minus a band. Env vars SCORE_* pin any of them to a fixed value.
    """
    scores = scope.run(
        "MATCH (:Performance {eventId: $eventId})-[s:SIMILAR_TO {mode: $mode}]->(:Performance {eventId: $eventId}) "
        "RETURN s.rank AS rank, s.score AS score",
        mode=mode,
    )
    reference: dict = {}
    th = dict(DEFAULT_THRESHOLDS)
    if scores:
        all_scores = np.array([r["score"] for r in scores])
        best = np.array([r["score"] for r in scores if r["rank"] == 1] or all_scores)
        th["similar"] = float(np.median(all_scores))
        th["very"] = max(float(np.median(best)), th["similar"] + 0.05)
        th["weak"] = th["similar"] - settings.score_weak_band
        reference = {"knnMedian": round(th["similar"], 2), "bestNeighbourMedian": round(float(np.median(best)), 2), "pairs": len(scores)}
    for key, pinned in (("very", settings.score_very_similar), ("similar", settings.score_similar), ("weak", settings.score_weak)):
        if pinned is not None:
            th[key] = pinned
    return th, reference


def explain(
    scope: graph.EventScope, a_id: str, b_id: str, mode: str, lang: str = "pt", budget: llm.Budget | None = None
) -> dict:
    lang = i18n.norm_lang(lang)
    performances = {p["id"]: p for p in scope.fetch_performances()}
    if a_id not in performances or b_id not in performances:
        raise NotFound("i18n:performance_not_found")
    a, b = performances[a_id], performances[b_id]
    rel = scope.run(
        f"""
        MATCH (:Performance {{id: $a, eventId: $eventId}})-[s:SIMILAR_TO {{mode: $mode}}]-(:Performance {{id: $b, eventId: $eventId}})
        RETURN s.cosine AS cosine, s.euclidean AS euclidean, s.score AS score,
               s.{'explanation_en' if lang == 'en' else 'explanation'} AS explanation
        ORDER BY s.score DESC LIMIT 1
        """,
        a=a_id, b=b_id, mode=mode,
    )
    th, reference = score_thresholds(scope, mode)
    if rel:
        scores = {k: rel[0][k] for k in ("cosine", "euclidean", "score")}
        v = verdict(scores["score"], th, reference, lang)
        # cached texts were written for similar pairs; regenerate if the calibrated verdict disagrees
        if rel[0]["explanation"] and v["similar"]:
            return {"text": rel[0]["explanation"], "scores": scores, "verdict": v, "cached": True}
    else:
        emb = scope.fetch_embeddings()
        if a_id not in emb or b_id not in emb:
            raise NotFound("i18n:run_first")
        vectors = {pid: np.array(v[mode]) for pid, v in emb.items()}
        if a.get("isGenerated") or b.get("isGenerated"):
            # A composition is embedded with NumPy (see compose): compare both, and scale, in that space.
            vectors = fastpath_local.embed_all([performances[pid] for pid in emb], settings.fastpath(mode))
        va, vb = vectors[a_id], vectors[b_id]
        scale = float(np.median([np.linalg.norm(v) for v in vectors.values()])) or 1.0
        cosine = float(va @ vb / ((np.linalg.norm(va) * np.linalg.norm(vb)) or 1.0))
        euclidean = 1.0 / (1.0 + float(np.linalg.norm(va / scale - vb / scale)))
        scores = {"cosine": round(cosine, 4), "euclidean": round(euclidean, 4),
                  "score": round(settings.cosine_weight * cosine + (1 - settings.cosine_weight) * euclidean, 4)}
    v = verdict(scores["score"], th, reference, lang)
    text = llm.explain(
        {"name": i18n.display_name(a, lang), "facts": i18n.facts(melody_facts(a["notes"]), lang)},
        {"name": i18n.display_name(b, lang), "facts": i18n.facts(melody_facts(b["notes"]), lang)},
        scores,
        MODE_LABELS[lang][mode],
        v,
        lang,
        budget,
    )
    if rel:
        scope.save_explanation(a_id, b_id, mode, text, lang)
    return {"text": text, "scores": scores, "verdict": v, "cached": False}


# ---------- composition ----------

def _load_cache(scope: graph.EventScope) -> dict:
    """Rebuilds, from the graph, what composing needs to place a new melody. Nothing is kept in memory."""
    performances = scope.fetch_performances()
    emb = scope.fetch_embeddings()
    perfs = [p for p in performances if p["id"] in emb and p.get("x_full") is not None]
    if not perfs:
        raise NotFound("i18n:run_first")
    tribe_index = {t["id"]: int(t["index"]) for t in scope.fetch_tribes()}
    ids = [p["id"] for p in perfs]
    results = {}
    for mode in MODES:
        # The new melody is embedded with NumPy, so the members are too: AGA draws other random vectors, and a vector
        # from one grid compared with vectors from another lands in a Tribe by chance. Tribes and the map stay AGA's.
        local = fastpath_local.embed_all(perfs, settings.fastpath(mode))
        matrix = np.vstack([local[i] for i in ids])
        labels = np.array([tribe_index[p[f"tribe_{mode}"]] for p in perfs])
        indexes = sorted(set(labels.tolist()))
        unit = analytics.normalize(matrix)
        centroids = np.zeros((max(indexes) + 1, matrix.shape[1]))
        for k in indexes:
            centroids[k] = unit[labels == k].mean(axis=0)
        results[mode] = {
            "matrix": matrix, "labels": labels, "centroids": analytics.normalize(centroids),
            "coords": np.array([[p[f"x_{mode}"], p[f"y_{mode}"]] for p in perfs]),
        }
    return {"ids": ids, "results": results}


def compose(scope: graph.EventScope, target_tribe: str, budget: llm.Budget | None = None) -> dict:
    cache = _load_cache(scope)
    tribe_rows = scope.run("MATCH (t:Tribe {id: $id, eventId: $eventId}) RETURN t {.*} AS t", id=target_tribe)
    if not tribe_rows:
        raise NotFound("i18n:tribe_not_found")
    tribe = tribe_rows[0]["t"]
    tribe["facts"] = json.loads(tribe.get("factsJson") or "{}")
    mode = tribe["mode"]

    members = scope.run(
        """
        MATCH (p:Performance {eventId: $eventId})-[:IN_TRIBE {mode: $mode}]->(:Tribe {id: $id, eventId: $eventId})
        WHERE NOT coalesce(p.isGenerated, false)
        RETURN p.id AS id ORDER BY p.isBot, rand() LIMIT 3
        """,
        mode=mode, id=target_tribe,
    )
    performances = {p["id"]: p for p in scope.fetch_performances()}
    from .notes import CODE_TO_NAME

    examples = [
        [{"note": CODE_TO_NAME[n["code"]], "t": round(n["t"])} for n in performances[m["id"]]["notes"]]
        for m in members if m["id"] in performances
    ]
    placed = cache["results"][mode]

    def lands_in_tribe(notes: list[dict]) -> bool:
        vec = fastpath_local.embed_all([{"id": "new", "notes": notes}], settings.fastpath(mode))["new"]
        _, index, _ = analytics.place(vec, cache["ids"], placed["matrix"], placed["coords"], placed["centroids"])
        return tribe_id(scope.event_id, mode, int(index)) == target_tribe

    composition = llm.compose(tribe, examples, budget, lands_in_tribe)
    perf_id = scope.add_performance(composition["title"], composition["notes"], is_generated=True, archetype="ia")
    if perf_id is None:
        raise NotFound("i18n:event_not_found")
    scope.run(
        "MATCH (p:Performance {id: $id, eventId: $eventId}) SET p.generatedText = $text, p.generatedText_en = $text_en, "
        "p.name_en = $title_en, p.composedFor = $tribe",
        id=perf_id, text=composition["text"], text_en=composition["text_en"], title_en=composition["title_en"], tribe=target_tribe,
    )

    new_perf = {"id": perf_id, "notes": composition["notes"]}
    # The new melody is always placed with the NumPy embedding (a single melody; a whole AGA run per composition would bill a session for nothing).
    new_vecs = {m: fastpath_local.embed_all([new_perf], settings.fastpath(m))[perf_id] for m in MODES}

    ids = cache["ids"]
    props: dict = {
        "emb_full": new_vecs["full"].tolist(), "emb_notes": new_vecs["notes"].tolist(),
        "factsJson": json.dumps(melody_facts(composition["notes"]), ensure_ascii=False),
        "notesPerSecond": melody_facts(composition["notes"])["notesPerSecond"],
        "resultsAt": int(time.time() * 1000),
    }
    sims = []
    landed = {}
    for m in MODES:
        r = cache["results"][m]
        xy, tribe_index, neighbors = analytics.place(new_vecs[m], ids, r["matrix"], r["coords"], r["centroids"])
        props[f"x_{m}"], props[f"y_{m}"] = float(xy[0]), float(xy[1])
        landed[m] = tribe_id(scope.event_id, m, int(tribe_index))
        props[f"tribe_{m}"] = landed[m]
        matrix = np.vstack([r["matrix"], new_vecs[m]])
        candidates = [(perf_id, nid, s) for nid, s in neighbors]
        sims.extend(analytics.rerank(ids + [perf_id], matrix, candidates, 5, settings.cosine_weight, m))

    scope.run("MATCH (p:Performance {id: $id, eventId: $eventId}) SET p += $props", id=perf_id, props=props)
    scope.run(
        """
        MATCH (p:Performance {id: $id, eventId: $eventId})
        UNWIND $tribes AS t
        MATCH (tr:Tribe {id: t.tribe, eventId: $eventId})
        CREATE (p)-[:IN_TRIBE {mode: t.mode}]->(tr)
        """,
        id=perf_id, tribes=[{"mode": m, "tribe": landed[m]} for m in MODES],
    )
    scope.run(
        """
        UNWIND $sims AS s
        MATCH (a:Performance {id: s.source, eventId: $eventId}), (b:Performance {id: s.target, eventId: $eventId})
        CREATE (a)-[:SIMILAR_TO {mode: s.mode, rank: s.rank, cosine: s.cosine, euclidean: s.euclidean, score: s.score}]->(b)
        """,
        sims=sims,
    )
    return {
        "performanceId": perf_id,
        "title": composition["title"],
        "text": composition["text"],
        "title_en": composition["title_en"],
        "text_en": composition["text_en"],
        "generatedBy": composition["generatedBy"],
        "notes": composition["notes"],
        "targetTribe": target_tribe,
        "landedTribe": landed[mode],
        "landedInTarget": landed[mode] == target_tribe,
        "x": props[f"x_{mode}"],
        "y": props[f"y_{mode}"],
        "neighbors": [s for s in sims if s["mode"] == mode],
    }
