"""Runs another script with the Aura credentials file loaded into the environment, printing nothing of it.

    uv run --project server python scripts/with_credentials.py credentials/<file>.txt scripts/check_aga.py CODE [CODE ...]

The file is the one Aura gives when the instance is created (KEY=value lines). Names are mapped to what the server
reads (NEO4J_USERNAME -> NEO4J_USER, AURA_INSTANCEID -> AURA_INSTANCE_ID). The file is git-ignored; this script
only reads it, never copies or prints it.
"""

import os
import re
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RENAMED = {"NEO4J_USERNAME": "NEO4J_USER", "AURA_INSTANCEID": "AURA_INSTANCE_ID"}
SKIPPED = {"AURA_INSTANCENAME"}

if len(sys.argv) < 3:
    raise SystemExit(__doc__)
credentials, script = Path(sys.argv[1]), sys.argv[2]
for line in credentials.read_text().splitlines():
    match = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$", line)
    if match and match.group(1) not in SKIPPED:
        os.environ[RENAMED.get(match.group(1), match.group(1))] = match.group(2).strip("\"'")
os.environ["FASTPATH_BACKEND"] = "aga"
sys.argv = sys.argv[2:]
sys.path.insert(0, str(ROOT / "server"))
runpy.run_path(script, run_name="__main__")
