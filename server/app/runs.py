"""One FastPath run at a time per Event, tracked in memory.

Each Event has its own record, so two Events run side by side without touching each other. A second request
for an Event that is already running is refused with a clear message. The record is lost on restart, which is
fine: the results are in the graph, and the Stage reads them from there.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import traceback

import numpy as np

from . import analytics, embeddings, events, i18n, llm
from .config import MODES, settings
from .facts import melody_facts, tribe_facts
from .graph import EventScope

log = logging.getLogger(__name__)

MIN_MELODIES = 3

STEPS = [
    ("read", "Lendo as melodias do Neo4j"),
    ("project", "Projetando o grafo no Aura Graph Analytics"),
    ("fastpath_full", "FastPath: notas + tempo"),
    ("fastpath_notes", "FastPath: só notas"),
    ("knn", "KNN: vizinhos mais próximos"),
    ("rerank", "Rerank euclidiano, tribos e mapa"),
    ("llm", "IA generativa: tribos e perfis"),
    ("write", "Gravando os resultados no grafo"),
]


class MinMelodies(RuntimeError):
    pass


class RunInProgress(Exception):
    pass


class EventNotFound(Exception):
    pass


_lock = threading.Lock()
_jobs: dict[str, dict] = {}


def _fresh() -> dict:
    return {"status": "idle", "step": None, "done": [], "llmLimited": False, "steps": [{"id": s, "label": label} for s, label in STEPS]}


def get(event_code: str) -> dict:
    """A snapshot of the run record of this Event (idle when it never ran since the server started)."""
    with _lock:
        job = _jobs.get(event_code)
        return {**job, "done": list(job["done"])} if job else _fresh()


def forget(event_code: str) -> None:
    with _lock:
        _jobs.pop(event_code, None)


def reset() -> None:
    with _lock:
        _jobs.clear()


def start(code: str, *, background: bool = True) -> dict:
    """Starts a run for this Event. Raises RunInProgress when it is already running."""
    event_code = events.normalize_event_code(code)
    if event_code is None or EventScope(event_code).get() is None:
        raise EventNotFound
    job = {
        **_fresh(),
        "status": "running",
        "startedAt": int(time.time() * 1000),
        "llm": llm.enabled(),
        "backend": settings.backend,
        "simulated": settings.backend == "local",
        "llmLimited": False,
    }
    with _lock:
        if _jobs.get(event_code, {}).get("status") == "running":
            raise RunInProgress
        _jobs[event_code] = job
    events.touch(event_code)

    def target() -> None:
        try:
            _execute(EventScope(event_code), job)
            _update(job, status="done")
        except Exception as exc:
            if not isinstance(exc, (embeddings.EngineUnavailable, MinMelodies)):
                log.error(traceback.format_exc())
            _update(job, status="error", error=str(exc))

    if background:
        threading.Thread(target=target, daemon=True).start()
    else:
        target()
    return get(event_code)


def _update(job: dict, **fields) -> None:
    with _lock:
        job.update(fields)


def _step(job: dict, step: str) -> None:
    with _lock:
        job["step"] = step
        if step not in job["done"]:
            job["done"].append(step)


def _execute(scope: EventScope, job: dict) -> None:
    started = time.time()
    _step(job, "read")
    performances = scope.fetch_performances()
    if len(performances) < MIN_MELODIES:
        raise MinMelodies("i18n:min_melodies")

    embedded = embeddings.compute(scope, performances, lambda step: _step(job, step))
    embeddings_by_id, knn = embedded.vectors, embedded.knn
    _update(job, backend=embedded.engine, simulated=embedded.simulated)

    _step(job, "rerank")
    perfs = [p for p in performances if p["id"] in embeddings_by_id]
    ids = [p["id"] for p in perfs]
    by_id = {p["id"]: p for p in perfs}
    facts = {p["id"]: melody_facts(p["notes"]) for p in perfs}

    results: dict[str, dict] = {}
    for mode in MODES:
        matrix = np.vstack([embeddings_by_id[i][mode] for i in ids])
        candidates = (knn or {}).get(mode) or analytics.cosine_candidates(ids, matrix, settings.knn_candidates)
        similar = analytics.rerank(ids, matrix, candidates, settings.knn_top_k, settings.cosine_weight, mode)
        labels, centroids = analytics.cluster(matrix)
        coords = analytics.layout(matrix)
        if mode != "full":
            coords = analytics.align(results["full"]["coords"], coords)
        results[mode] = {"matrix": matrix, "similar": similar, "labels": labels, "centroids": centroids, "coords": coords}

    originality = analytics.originality(ids, results["full"]["similar"])

    _step(job, "llm")
    budget = llm.Budget(scope, settings.max_llm_calls_per_event)
    tribes: list[dict] = []
    for mode in MODES:
        labels = results[mode]["labels"]
        mode_tribes = []
        for index in sorted(set(labels.tolist())):
            members = [ids[i] for i in range(len(ids)) if labels[i] == index]
            mode_tribes.append(
                {"id": tribe_id(scope.event_id, mode, index), "mode": mode, "index": index, "memberIds": members,
                 "facts": tribe_facts([facts[m] for m in members])}
            )
        names = llm.name_tribes(mode_tribes, budget)
        for t in mode_tribes:
            t.update(names[t["id"]])
        tribes.extend(mode_tribes)
    tribe_by_id = {t["id"]: t for t in tribes}

    first_neighbor = {r["source"]: r["target"] for r in results["full"]["similar"] if r["rank"] == 1}
    people = []
    for i, pid in enumerate(ids):
        p = by_id[pid]
        if p.get("isBot") or p.get("isGenerated"):
            continue
        mate = by_id.get(first_neighbor.get(pid, ""))
        tribe = tribe_by_id[tribe_id(scope.event_id, "full", int(results["full"]["labels"][i]))]
        people.append({
            "id": pid, "name": p["name"], "facts": facts[pid], "originality": originality[pid],
            "tribeName": tribe["name"], "tribeName_en": tribe["name_en"],
            "soulmate": None if mate is None else (mate["name"] if not mate.get("isBot") else f"o eco robô {mate['name']}"),
            "soulmate_en": None if mate is None else (
                i18n.display_name(mate, "en") if not mate.get("isBot") else f"the echo bot {i18n.display_name(mate, 'en')}"
            ),
        })
    profiles = llm.profiles(people, budget) if people else {}
    _update(job, llmLimited=budget.exhausted)

    _step(job, "write")
    now = int(time.time() * 1000)
    rows = []
    for i, pid in enumerate(ids):
        props = {
            "emb_full": embeddings_by_id[pid]["full"].tolist(),
            "emb_notes": embeddings_by_id[pid]["notes"].tolist(),
            "originality": originality[pid],
            "notesPerSecond": facts[pid]["notesPerSecond"],
            "factsJson": json.dumps(facts[pid], ensure_ascii=False),
            "resultsAt": now,
        }
        for mode in MODES:
            props[f"x_{mode}"] = float(results[mode]["coords"][i, 0])
            props[f"y_{mode}"] = float(results[mode]["coords"][i, 1])
            props[f"tribe_{mode}"] = tribe_id(scope.event_id, mode, int(results[mode]["labels"][i]))
        if pid in profiles:
            for field in ("title", "text"):
                props[f"profile{field.title()}"] = profiles[pid][field]
                props[f"profile{field.title()}_en"] = profiles[pid][f"{field}_en"]
        rows.append({"id": pid, "props": props})

    db_tribes = [
        {"id": t["id"], "mode": t["mode"], "index": t["index"], "name": t["name"], "description": t["description"],
         "name_en": t["name_en"], "description_en": t["description_en"],
         "size": len(t["memberIds"]), "memberIds": t["memberIds"], "factsJson": json.dumps(t["facts"], ensure_ascii=False)}
        for t in tribes
    ]
    similar = [r for mode in MODES for r in results[mode]["similar"]]
    scope.write_results(rows, db_tribes, similar)

    _update(job, elapsedSeconds=round(time.time() - started, 1), people=len(people), total=len(ids))


def tribe_id(event_id: str, mode: str, index: int) -> str:
    """Tribe ids are unique across Events. Nothing reads the mode or the index back out of this string:
    the Tribe node carries them as properties."""
    return f"{event_id}-{mode}-{index}"
