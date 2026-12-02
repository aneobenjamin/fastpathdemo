"""Creates constraints, the 8 Note nodes and the echo bots (behaviour archetypes) of ONE Event.

Usage: server/.venv/bin/python scripts/seed.py EVENT_CODE [--per-archetype 6] [--reset]

This talks to the database directly (with the credentials in server/.env), so it needs no Presenter code.
The same thing is the "Criar ecos robôs" button on the Stage, which does ask for the Presenter code.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))

from app import bots, graph, stage  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("event_code")
    parser.add_argument("--per-archetype", type=int, default=6)
    parser.add_argument("--reset", action="store_true", help="apaga TODAS as performances do Event antes (inclusive humanas)")
    args = parser.parse_args()

    graph.ensure_schema()
    if graph.EventScope(args.event_code.upper()).get() is None:
        sys.exit(f"Event {args.event_code} não existe neste banco.")
    removed = stage.reset(args.event_code, keep_bots=not args.reset)["removed"]
    created = stage.seed(args.event_code, args.per_archetype)["bots"]
    print(f"Removidas: {removed}. Bots criados: {created} ({len(bots.ARCHETYPES)} arquétipos).")


if __name__ == "__main__":
    main()
