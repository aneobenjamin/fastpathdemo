"""Test harness: the API is exercised over HTTP against a throwaway local Neo4j.

The tests never read the real environment and never reach Aura:
- every Settings is built here, with the Aura, LLM and AGA values forced empty;
- the database must be on localhost (the tests wipe it between runs).

Start a disposable database (see the README, "Testes") and run `uv run pytest`.
Set REQUIRE_NEO4J=1 (CI does) to fail instead of skip when the database is unreachable.
"""

from __future__ import annotations

import os
import time
from urllib.parse import urlparse

import pytest
from fastapi.testclient import TestClient
from neo4j import GraphDatabase

from app import aga_sessions, graph, ratelimit, runs
from app.config import Settings, configure
from app.main import create_app

TEST_URI = os.getenv("NEO4J_TEST_URI", "bolt://localhost:7687")
TEST_USER = os.getenv("NEO4J_TEST_USER", "neo4j")
TEST_PASSWORD = os.getenv("NEO4J_TEST_PASSWORD", "testpassword")

# The Vite dev server: the only browser origin besides the API itself that a test lets in.
DEV_ORIGIN = "http://localhost:5173"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def make_settings(**overrides) -> Settings:
    """Settings for tests: local Neo4j, NumPy engine, no Aura, no LLM. Ignores the process environment."""
    values = dict(
        neo4j_uri=TEST_URI,
        neo4j_user=TEST_USER,
        neo4j_password=TEST_PASSWORD,
        neo4j_database=None,
        backend="local",
        aura_client_id=None,
        aura_client_secret=None,
        aura_project_id=None,
        aura_instance_id=None,
        openai_api_key=None,
        openai_base_url=None,
        gcp_project=None,
        cors_origins=(DEV_ORIGIN,),
        web_dist=None,
        rate_limit_writes_per_min=300,
        rate_limit_reads_per_min=3000,
        max_performances_per_event=300,
        max_events_per_day=1000,
    )
    values.update(overrides)
    return Settings(**values)


def _wait_for_neo4j(seconds: float) -> Exception | None:
    """Tries to connect until it works or the time is up. Returns the last error, or None when it connected."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            with GraphDatabase.driver(TEST_URI, auth=(TEST_USER, TEST_PASSWORD)) as driver:
                driver.verify_connectivity()
            return None
        except Exception as exc:
            if time.monotonic() >= deadline:
                return exc
            time.sleep(3)


@pytest.fixture(scope="session")
def neo4j_ready() -> None:
    host = urlparse(TEST_URI).hostname
    if host not in LOCAL_HOSTS:
        pytest.exit(f"NEO4J_TEST_URI must point to localhost (the tests wipe the database); got host {host!r}", 2)
    required = os.getenv("REQUIRE_NEO4J") == "1"
    # CI starts the database in parallel with the job and may need a minute or two; locally we do not wait.
    error = _wait_for_neo4j(180 if required else 0)
    if error is not None:
        message = f"No local Neo4j at {TEST_URI} ({type(error).__name__}). See the README, section 'Testes'."
        if required:
            pytest.fail(message, pytrace=False)
        pytest.skip(message)


@pytest.fixture
def settings(neo4j_ready) -> Settings:
    return make_settings()


@pytest.fixture
def client(settings: Settings):
    """A running API on an empty database."""
    with GraphDatabase.driver(TEST_URI, auth=(TEST_USER, TEST_PASSWORD)) as driver:
        driver.execute_query("MATCH (n) DETACH DELETE n")
    runs.reset()
    ratelimit.reset()
    aga_sessions.sessions.reset()
    with TestClient(create_app(settings)) as api:
        yield api
    graph.close()
    configure(None)
