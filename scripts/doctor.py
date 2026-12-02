"""Says whether the demo is ready for an Event. Manual; CI never runs it.

    uv run --project server python scripts/doctor.py [--skip-fastpath]

With the Aura credentials file (the one the Console gives you), without copying it anywhere:

    uv run --project server python scripts/with_credentials.py credentials/<file>.txt scripts/doctor.py

See `server/app/doctor.py`.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from app.doctor import main  # noqa: E402

raise SystemExit(main())
