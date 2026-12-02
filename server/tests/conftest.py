"""Test harness: the API is exercised over HTTP against a throwaway local Neo4j.

The tests never read the real environment and never reach Aura:
- every Settings is built here, with the Aura, LLM and AGA values forced empty;
- the database must be on localhost (the tests wipe it between runs).

Start a disposable database (see the README, "Testes") and run `uv run pytest`.
Set REQUIRE_NEO4J=1 (CI does) to fail instead of skip when the database is unreachable.
"""

from __future__ import annotations

import os
from urllib.parse import urlparse

import pytest
from fastapi.testclient import TestClient
from neo4j import GraphDatabase

from app import graph, pipeline
from app.config import Settings, configure
from app.main import create_app

TEST_URI = os.getenv("NEO4J_TEST_URI", "bolt://localhost:7687")
TEST_USER = os.getenv("NEO4J_TEST_USER", "neo4j")
TEST_PASSWORD = os.getenv("NEO4J_TEST_PASSWORD", "testpassword")

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def make_settings(**overrides) -> Settings:
    """Settings for tests: local Neo4j, NumPy engine, no Aura, no LLM. Ignores the process environment."""
    values = dict(
        neo4j_uri=TEST_URI,
        neo4j_user=TEST_USER,
        neo4j_password=TEST_PASSWORD,
        neo4j_database=None,
        backend="local",
        fallback_local=False,
        aura_client_id=None,
        aura_client_secret=None,
        aura_project_id=None,
        aura_instance_id=None,
        openai_api_key=None,
        openai_base_url=None,
    )
    values.update(overrides)
    return Settings(**values)


@pytest.fixture(scope="session")
def neo4j_ready() -> None:
    host = urlparse(TEST_URI).hostname
    if host not in LOCAL_HOSTS:
        pytest.exit(f"NEO4J_TEST_URI must point to localhost (the tests wipe the database); got host {host!r}", 2)
    try:
        with GraphDatabase.driver(TEST_URI, auth=(TEST_USER, TEST_PASSWORD)) as driver:
            driver.verify_connectivity()
    except Exception as exc:
        message = f"No local Neo4j at {TEST_URI} ({type(exc).__name__}). See the README, section 'Testes'."
        if os.getenv("REQUIRE_NEO4J") == "1":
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
    pipeline.job.update(status="idle", step=None, done=[])
    pipeline._cache.clear()
    with TestClient(create_app(settings)) as api:
        yield api
    graph.close()
    configure(None)
