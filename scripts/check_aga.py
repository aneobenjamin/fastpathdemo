"""Smoke test of the Aura Graph Analytics path for ONE Event: session, projection, FastPath and KNN.

    uv run --project server python scripts/check_aga.py EVENT_CODE [EVENT_CODE ...]

With several codes the Events run at the same time (each in its own session). This spends money: a session is
billed by the minute (10-minute minimum), so the script ends every session it created. Pass --keep to leave them.
It prints only counts and timings, never credentials.
"""

import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from app import aga_sessions, fastpath_aga  # noqa: E402
from app.config import settings  # noqa: E402
from app.graph import EventScope  # noqa: E402


def check(code: str, results: dict) -> None:
    started = time.time()

    def step(name: str) -> None:
        print(f"[{code}] {time.time() - started:5.0f}s  etapa: {name}", flush=True)

    try:
        scope = EventScope(code)
        gds = aga_sessions.sessions.get_or_create(code)
        step("sessão pronta")
        performances = scope.fetch_performances()
        embeddings, knn = fastpath_aga.run(gds, code, scope.node_id_map(), settings.knn_candidates, step)
        some = next(iter(embeddings.values()))
        results[code] = {
            "performances": len(performances),
            "embeddings": len(embeddings),
            "dim": len(some["full"]),
            "pairs": {m: len(v) for m, v in knn.items()},
            "seconds": round(time.time() - started),
        }
    except Exception as exc:
        results[code] = {"error": aga_sessions.error_key(exc), "type": type(exc).__name__}


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    keep = "--keep" in sys.argv
    if not args:
        raise SystemExit(__doc__)
    results: dict = {}
    threads = [threading.Thread(target=check, args=(code.upper(), results)) for code in args]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    for code, outcome in results.items():
        print(code, outcome)
    if not keep:
        for code in results:
            print(code, "encerrada:", aga_sessions.sessions.release(code))


main()
