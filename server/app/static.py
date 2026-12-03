"""Serves the compiled front (Vite's `dist`) from the same server as the API: one URL, one origin.

The front uses hash routes (`#/novo`, `#/palco/<code>`), so the server needs no rule for page paths: it only has to
hand out files. A path that is not a file is a plain 404, never `index.html`; in particular an unknown `/api/...`
path answers 404 JSON, so a mistyped API call is never mistaken for a page.
"""

import logging
from pathlib import Path

from fastapi import FastAPI
from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles

# Vite names the files under assets/ after their content, so they can be kept forever.
IMMUTABLE = "public, max-age=31536000, immutable"
# Everything else (index.html above all) must be re-checked, or a new revision would not show up.
REVALIDATE = "no-cache"


class FrontFiles(StaticFiles):
    async def __call__(self, scope, receive, send):
        # Whatever the API does not know under /api is a 404 JSON for every method (not 405, not a page).
        if scope["type"] == "http" and (scope["path"] == "/api" or scope["path"].startswith("/api/")):
            raise HTTPException(status_code=404)
        await super().__call__(scope, receive, send)

    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304):
            response.headers["Cache-Control"] = IMMUTABLE if path.startswith("assets/") else REVALIDATE
        return response


def mount_front(app: FastAPI, directory: str) -> bool:
    """Mounts the front at "/" when `directory` holds a build. Call it after every API route is registered."""
    root = Path(directory)
    if not (root / "index.html").is_file():
        logging.warning("No front build in %s: serving only the API (run `npm run build` in web/).", root)
        return False
    app.mount("/", FrontFiles(directory=root, html=True), name="front")
    return True
