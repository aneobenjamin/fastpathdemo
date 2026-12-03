"""Starts the API on this computer. Use it through `with_credentials.py` to talk to the real Aura Pro:

    uv run --project server python scripts/with_credentials.py credentials/<file>.txt scripts/serve.py [--port 8000]

It also serves the front from `web/dist` when it has been built (`npm run build` in web/), at the same address.
Nothing is copied to a file: the credentials only live in this process' environment. It also points Python at the
certifi CA bundle (macOS Python cannot verify the Aura certificate otherwise). Stop it with Ctrl+C: an AGA session an
Event opened is billed until it is ended, so end it on the Stage (or let the idle limit do it) before you stop.
"""

import argparse
import os

import certifi
import uvicorn

os.environ.setdefault("SSL_CERT_FILE", certifi.where())
# The Vite dev server (another port) is the only browser origin besides the API itself.
os.environ.setdefault("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")

parser = argparse.ArgumentParser()
parser.add_argument("--port", type=int, default=8000)
parser.add_argument("--host", default="127.0.0.1")
args = parser.parse_args()

uvicorn.run("app.main:create_app", factory=True, host=args.host, port=args.port, log_level="info")
