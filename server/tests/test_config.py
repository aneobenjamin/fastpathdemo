import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings, configure
from app.main import create_app

from .conftest import TEST_PASSWORD, make_settings

SERVER_DIR = Path(__file__).resolve().parent.parent
AURA_VARIABLES = ("AURA_CLIENT_ID", "AURA_CLIENT_SECRET", "AURA_PROJECT_ID", "AURA_INSTANCE_ID")


def test_importing_the_app_reads_no_settings():
    # A fresh interpreter: importing every module must not load the environment or open a connection.
    code = (
        "import os; os.environ['NEO4J_URI'] = 'bolt://not-a-real-host.invalid:7687'\n"
        "import app.main, app.pipeline, app.ask, app.config as c\n"
        "assert c._current is None, 'settings were loaded at import time'\n"
    )
    result = subprocess.run([sys.executable, "-c", code], cwd=SERVER_DIR, capture_output=True, text=True)

    assert result.returncode == 0, result.stderr


def test_settings_read_the_environment_when_built_not_before(monkeypatch):
    monkeypatch.setenv("KNN_TOP_K", "7")
    first = Settings()
    monkeypatch.setenv("KNN_TOP_K", "9")

    assert first.knn_top_k == 7
    assert Settings().knn_top_k == 9


def test_a_failed_aga_session_does_not_fall_back_to_numpy_by_default(monkeypatch):
    monkeypatch.delenv("FASTPATH_FALLBACK_LOCAL", raising=False)

    assert Settings().fallback_local is False


def test_the_app_builds_without_any_aura_variable(monkeypatch, neo4j_ready):
    for name in AURA_VARIABLES:
        monkeypatch.delenv(name, raising=False)

    with TestClient(create_app(make_settings())) as api:
        body = api.get("/api/health").json()
    configure(None)

    assert body["agaConfigured"] is False


def test_injected_settings_win_over_the_environment(monkeypatch, neo4j_ready):
    monkeypatch.setenv("NEO4J_URI", "bolt://not-a-real-host.invalid:7687")
    monkeypatch.setenv("FASTPATH_BACKEND", "aga")

    with TestClient(create_app(make_settings())) as api:
        body = api.get("/api/health").json()
    configure(None)

    assert body["neo4j"] is True
    assert body["backend"] == "local"


def test_the_health_response_does_not_carry_the_database_password(client):
    assert TEST_PASSWORD not in client.get("/api/health").text
