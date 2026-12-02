"""`doctor` says in plain words whether the demo is ready, and never shows a secret."""

from pathlib import Path

import pytest
from graphdatascience.error.feature_not_enabled import FeatureNotEnabledError
from graphdatascience.session.aura_api import AuraApiError

from app import aga_sessions, ai, doctor
from app.aga_sessions import AgaSessions
from app.ai import FakeAdapter

from .conftest import make_settings
from .fake_aga import FakeAura
from .test_events import cypher

SECRETS = {
    "aura_client_id": "client-id-SECRETVALUE1",
    "aura_client_secret": "client-secret-SECRETVALUE2",
    "aura_project_id": "project-SECRETVALUE3",
    "aura_instance_id": "instance-SECRETVALUE4",
    "neo4j_password": "testpassword",
}
PROBE = "fastpath-music-drxprbe2"


def aga_settings(**extra):
    return make_settings(**{"backend": "aga", "ai_provider": "none", **SECRETS, **extra})


@pytest.fixture
def settings():
    return aga_settings()


@pytest.fixture
def aura(client, monkeypatch):
    fake = FakeAura()
    monkeypatch.setenv("FP_DIMENSION", "3")  # the fake FastPath answers with 3 numbers per melody
    monkeypatch.setattr(aga_sessions, "sessions", AgaSessions(lambda: fake, sleep=lambda s: None))
    return fake


def tls_ok(host, cafile):
    return None


def run(**kwargs):
    kwargs.setdefault("tls_probe", tls_ok)
    return doctor.run_all(**kwargs)


def by_name(results):
    return {r.name: r for r in results}


def probe_leftovers():
    return cypher("MATCH (n) WHERE n.eventId = $e OR n.id = $e RETURN count(n) AS n", e=doctor.PROBE_EVENT)[0]["n"]


# --- everything works -------------------------------------------------------------------------------------


def test_a_healthy_setup_passes_every_check_and_exits_zero(aura):
    results = run()

    assert {r.name: r.status for r in results} == {
        "Configuração": "ok", "Certificados (CA)": "ok", "API da Aura": "ok", "Banco (Neo4j)": "ok",
        "Limites das sessões AGA": "ok", "FastPath de verdade": "ok", "Modelo de linguagem": "warn",
    }
    assert doctor.exit_code(results) == 0
    assert "Pronta, com 1 aviso" in doctor.render(results)


def test_the_fastpath_probe_runs_on_a_real_session_and_ends_it(aura):
    clients = []
    original = aura.get_or_create

    def remember(**kwargs):
        clients.append(original(**kwargs))
        return clients[-1]

    aura.get_or_create = remember

    run()

    assert [c["session_name"] for c in aura.create_calls] == [PROBE]
    assert aura.delete_calls == [PROBE]
    [gds] = clients
    [projection] = gds.projections
    assert projection["events"] == {doctor.PROBE_EVENT}
    assert len(projection["performances"]) == 6
    assert gds.fast_path_modes == ["emb_full", "emb_notes"] or sorted(gds.fast_path_modes) == ["emb_full", "emb_notes"]


def test_the_probe_leaves_nothing_behind_in_the_database(aura):
    run()

    assert probe_leftovers() == 0


def test_the_probe_does_not_touch_the_data_of_a_real_event(aura, client):
    from .test_events import create
    from .test_performances import send

    event = create(client)
    send(client, event["eventCode"])

    run()

    assert cypher("MATCH (p:Performance {eventId: $e}) RETURN count(p) AS n", e=event["eventCode"])[0]["n"] == 1
    assert cypher("MATCH (e:Event {id: $e}) RETURN count(e) AS n", e=event["eventCode"])[0]["n"] == 1


def test_the_session_limits_found_are_shown(aura):
    detail = by_name(run())["Limites das sessões AGA"].detail

    assert "TTL ocioso 30 min" in detail and "teto de 3 sessões" in detail and "Hoje há 0 viva(s)" in detail


# --- the probe catches what only the first call shows ---------------------------------------------------


def test_a_feature_not_enabled_error_is_caught_by_the_probe_with_what_to_do(aura):
    aura.gds_failures.append(FeatureNotEnabledError("fast_path"))

    results = run()

    probe = by_name(results)["FastPath de verdade"]
    assert probe.status == "fail" and "Graph Analytics / FastPath" in probe.todo
    assert doctor.exit_code(results) == 1
    assert "NÃO está pronta" in doctor.render(results)
    assert aura.delete_calls == [PROBE] and probe_leftovers() == 0


@pytest.mark.parametrize(
    "failure, expected",
    [
        (AuraApiError("denied", 401), "Gere outras credenciais"),
        (AuraApiError("slow down", 429), "429"),
        (RuntimeError("something odd"), "Erro inesperado"),
    ],
)
def test_a_failed_session_creation_says_what_to_do_and_cleans_up(aura, failure, expected):
    aura.create_failures.append(failure)

    probe = by_name(run())["FastPath de verdade"]

    assert probe.status == "fail" and expected in probe.todo
    assert probe_leftovers() == 0


# --- the other checks ---------------------------------------------------------------------------------------


def test_bad_aura_credentials_fail_the_api_check_and_skip_the_probe(aura, monkeypatch):
    def refuse(self):
        raise AuraApiError("denied", 403)

    monkeypatch.setattr(aura, "list", lambda: refuse(None))

    results = by_name(run())

    assert results["API da Aura"].status == "fail" and "Gere outras credenciais" in results["API da Aura"].todo
    assert results["FastPath de verdade"].status == "skip" and aura.create_calls == []


@pytest.mark.parametrize("settings", [make_settings(backend="aga", ai_provider="none")])
def test_missing_aura_variables_are_named_without_their_values(client, settings):
    results = by_name(run())

    assert results["Configuração"].status == "fail"
    for name in ("AURA_CLIENT_ID", "AURA_CLIENT_SECRET", "AURA_PROJECT_ID", "AURA_INSTANCE_ID"):
        assert name in results["Configuração"].detail
    assert results["API da Aura"].status == "fail"


@pytest.mark.parametrize("settings", [aga_settings(neo4j_password="definitely-wrong-password")])
def test_a_wrong_database_password_is_named(client, settings, monkeypatch):
    monkeypatch.setattr(aga_sessions, "sessions", AgaSessions(lambda: FakeAura(), sleep=lambda s: None))

    result = by_name(run())["Banco (Neo4j)"]

    assert result.status == "fail" and "usuário ou a senha" in result.detail


@pytest.mark.parametrize("settings", [aga_settings(neo4j_database="nodatabasehere")])
def test_a_wrong_database_name_is_named(client, settings, monkeypatch):
    monkeypatch.setattr(aga_sessions, "sessions", AgaSessions(lambda: FakeAura(), sleep=lambda s: None))

    result = by_name(run())["Banco (Neo4j)"]

    assert result.status == "fail" and "database" in result.detail


@pytest.mark.parametrize("settings", [aga_settings(neo4j_uri="bolt://127.0.0.1:1")])
def test_an_unreachable_database_says_to_check_the_address(client, settings, monkeypatch):
    monkeypatch.setattr(aga_sessions, "sessions", AgaSessions(lambda: FakeAura(), sleep=lambda s: None))

    result = by_name(run())["Banco (Neo4j)"]

    assert result.status == "fail" and "NEO4J_URI" in result.todo


def test_the_database_check_shows_user_and_database(aura):
    detail = by_name(run())["Banco (Neo4j)"].detail

    assert "`neo4j`" in detail


def test_too_many_live_sessions_fail_the_limit_check_and_the_probe_is_not_started(aura):
    for letter in "ABC":
        aura.status[f"fastpath-music-{letter.lower() * 8}"] = "ready"

    results = by_name(run())

    assert results["Limites das sessões AGA"].status == "fail" and "MAX_AGA_SESSIONS" in results["Limites das sessões AGA"].todo
    assert results["FastPath de verdade"].status == "skip" and aura.create_calls == []


def test_the_sessions_of_other_uses_do_not_count_against_the_limit(aura):
    for n in range(5):
        aura.status[f"someone-elses-{n}"] = "ready"

    results = by_name(run())

    assert results["Limites das sessões AGA"].status == "ok" and "5 de outros usos" in results["API da Aura"].detail


def test_skip_fastpath_creates_no_session(aura):
    results = by_name(run(fastpath=False))

    assert results["FastPath de verdade"].status == "skip" and aura.create_calls == []


@pytest.mark.parametrize("settings", [make_settings(backend="local", ai_provider="none")])
def test_the_local_mode_says_it_is_a_simulation_and_skips_aura(client, settings):
    results = by_name(run())

    assert results["Configuração"].status == "warn" and "NumPy" in results["Configuração"].detail
    assert "API da Aura" not in results and "FastPath de verdade" not in results
    assert doctor.exit_code(list(results.values())) == 0


# --- certificates ----------------------------------------------------------------------------------------


def test_the_system_store_failing_while_certifi_works_is_a_warning_with_the_fix(aura):
    def system_fails(host, cafile):
        if cafile is None:
            raise OSError("unable to verify")

    result = by_name(run(tls_probe=system_fails))["Certificados (CA)"]

    assert result.status == "warn" and "SSL_CERT_FILE" in result.todo


def test_a_failing_certifi_connection_fails_the_check(aura):
    def always(host, cafile):
        raise OSError("nope")

    result = by_name(run(tls_probe=always))["Certificados (CA)"]

    assert result.status == "fail" and "VPN" in result.todo


# --- the model ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("settings", [aga_settings(ai_provider="gemini", gcp_project="demo-project")])
def test_a_model_that_answers_is_ok_with_its_latency(aura, settings):
    ai.use(FakeAdapter(lambda s, u: {"ok": True}))
    try:
        result = by_name(run(fastpath=False))["Modelo de linguagem"]
    finally:
        ai.reset()

    assert result.status == "ok" and "`gemini`" in result.detail and " s " in result.detail


@pytest.mark.parametrize("settings", [aga_settings(ai_provider="openai", openai_api_key="sk-secret-SECRETVALUE5", ai_timeout_seconds=1)])
def test_a_model_that_fails_fails_the_check_without_the_reason_text(aura, settings):
    def boom(s, u):
        raise RuntimeError("401 bad key sk-secret-SECRETVALUE5")

    ai.use(FakeAdapter(boom))
    try:
        result = by_name(run(fastpath=False))["Modelo de linguagem"]
    finally:
        ai.reset()

    assert result.status == "fail" and "SECRETVALUE5" not in result.detail + (result.todo or "")


def test_no_model_is_a_warning_not_a_failure(aura):
    result = by_name(run(fastpath=False))["Modelo de linguagem"]

    assert result.status == "warn" and "textos de reserva" in result.detail


@pytest.mark.parametrize("settings", [aga_settings(ai_provider="gemini", gcp_project="demo-project")])
def test_an_api_key_in_the_environment_is_named_as_the_reason_gemini_is_off(aura, settings, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "whatever-SECRETVALUE6")

    result = by_name(run(fastpath=False))["Modelo de linguagem"]
    shown = doctor.render([result])

    assert result.status == "fail" and "GEMINI_API_KEY" in result.todo and "SECRETVALUE6" not in shown


# --- the output ---------------------------------------------------------------------------------------


def test_no_secret_reaches_the_screen_even_when_every_error_carries_one(aura):
    leak = " ".join(SECRETS.values())
    aura.create_failures.append(RuntimeError(f"boom {leak}"))
    aura.gds_failures.append(RuntimeError(f"boom {leak}"))

    screen = doctor.render(run())

    for value in SECRETS.values():
        assert value not in screen, value
    assert "Traceback" not in screen and "File \"" not in screen


def test_scrub_hides_a_secret_that_got_into_a_message(client):
    text = doctor.scrub(f"url bolt://{SECRETS['aura_client_id']} and {SECRETS['neo4j_password']}")

    assert SECRETS["aura_client_id"] not in text and SECRETS["neo4j_password"] not in text and "***" in text


def test_the_output_never_prints_the_database_address(client, settings):
    shown = doctor.render(run(fastpath=False))

    assert "localhost" not in shown and "17687" not in shown and "bolt://" not in shown


def test_main_exits_nonzero_on_a_failure_and_zero_when_ready(aura):
    printed = []
    aura.gds_failures.append(FeatureNotEnabledError("fast_path"))
    original = doctor.default_tls_probe
    doctor.default_tls_probe = tls_ok
    try:
        bad = doctor.main([], out=printed.append, config=aga_settings())
        ok = doctor.main(["--skip-fastpath"], out=printed.append, config=aga_settings())
    finally:
        doctor.default_tls_probe = original

    assert bad == 1 and ok == 0
    assert any("abre uma sessão AGA real" in line for line in printed[:3])


def test_ci_never_runs_the_doctor():
    workflows = Path(__file__).resolve().parents[2] / ".github" / "workflows"

    for workflow in workflows.glob("*.yml"):
        assert "doctor" not in workflow.read_text(), workflow.name


def test_the_script_and_the_readme_document_the_command():
    root = Path(__file__).resolve().parents[2]

    assert "scripts/doctor.py" in (root / "README.md").read_text()
    assert (root / "scripts" / "doctor.py").is_file()
