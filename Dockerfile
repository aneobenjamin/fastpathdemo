# One image: the API and the front it serves. Build from the repository root:  docker build -t fastpath-music .
# No credential goes in: the server reads them from its environment (Secret Manager on Cloud Run).

# --- 1. The front: Vite builds web/ into static files. No VITE_* value is set, so the page calls its own origin.
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# --- 2. The API, with the built front beside it.
FROM python:3.12-slim AS app
ENV PYTHONUNBUFFERED=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    PATH=/opt/venv/bin:$PATH
RUN pip install --no-cache-dir uv
WORKDIR /app
COPY server/pyproject.toml server/uv.lock ./
RUN uv sync --locked --no-dev
COPY server/app ./app
COPY --from=web /web/dist ./web
ENV WEB_DIST=/app/web

RUN useradd --system --uid 10001 --no-create-home fastpath
USER 10001
# Cloud Run sets PORT. One process on purpose: the state of a run lives in memory (see docs/limits.md).
EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port ${PORT:-8080}"]
