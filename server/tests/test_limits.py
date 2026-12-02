"""Every cost limit refuses at the right moment, with the right message, without touching another Event."""

import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import aga_sessions, events, llm
from app.aga_sessions import AgaSessions
from app.config import Settings, load_settings
from app.config import settings as live_settings

from .conftest import make_settings
from .fake_aga import FakeAura
from .test_events import create, cypher, presenter
from .test_performances import send
from .test_presenter import seed
from .test_runs import job, people, start, wait_for_run

DOC = Path(__file__).resolve().parents[2] / "docs" / "limits.md"
# variable name -> Settings attribute
LIMITS = {
    "MAX_AGA_SESSIONS": "max_aga_sessions",
    "MAX_EVENTS_PER_DAY": "max_events_per_day",
    "MAX_PERFORMANCES_PER_EVENT": "max_performances_per_event",
    "GDS_SESSION_TTL_MIN": "session_ttl_minutes",
    "AGA_MAX_TOTAL_MINUTES": "aga_max_total_minutes",
    "MAX_LLM_CALLS_PER_EVENT": "max_llm_calls_per_event",
    "AGA_SWEEP_SECONDS": "aga_sweep_seconds",
    "EVENT_RETENTION_DAYS": "event_retention_days",
    "RATE_LIMIT_WRITES_PER_MIN": "rate_limit_writes_per_min",
    "RATE_LIMIT_READS_PER_MIN": "rate_limit_reads_per_min",
}


# --- one place, read at startup ------------------------------------------------------------------------------


def test_the_limits_document_matches_the_defaults_in_the_code(monkeypatch):
    for name in LIMITS:
        monkeypatch.delenv(name, raising=False)
    rows = dict(re.findall(r"^\| `([A-Z_]+)` \| `([^`]+)` \|", DOC.read_text(), flags=re.M))

    assert set(rows) == set(LIMITS), "docs/limits.md must list exactly the cost limits"
    for name, attribute in LIMITS.items():
        assert rows[name] == str(getattr(Settings(), attribute)), name


def test_the_documented_worst_case_is_there():
    text = DOC.read_text()

    assert "US$ 30" in text and "sem medição" in text


def test_a_limit_is_read_once_at_startup_and_a_new_value_needs_a_restart(client, monkeypatch):
    before = live_settings.max_events_per_day
    monkeypatch.setenv("MAX_EVENTS_PER_DAY", "1")

    assert live_settings.max_events_per_day == before  # the running server does not notice
    assert load_settings().max_events_per_day == 1  # the next start does


# --- events per day ------------------------------------------------------------------------------------------------


def post_event(client):
    return client.post("/api/events", json={"title": "Mais um"})


@pytest.mark.parametrize("settings", [make_settings(max_events_per_day=2)])
def test_creating_an_event_over_the_daily_limit_is_refused_with_a_clear_message(client, settings):
    create(client)
    create(client)

    refused = post_event(client)

    assert refused.status_code == 429 and refused.json()["detail"] == "i18n:events_daily_limit"
    assert cypher("MATCH (e:Event) RETURN count(e) AS n")[0]["n"] == 2


@pytest.mark.parametrize("settings", [make_settings(max_events_per_day=2)])
def test_the_daily_limit_counts_every_presenter_together_and_rolls_over_24_hours(client, settings):
    first, second = create(client), create(client)
    assert post_event(client).status_code == 429

    cypher("MATCH (e:Event {id: $c}) SET e.createdAt = datetime() - duration({hours: 25})", c=first["eventCode"])

    assert post_event(client).status_code == 201
    assert second["eventCode"]


@pytest.mark.parametrize("settings", [make_settings(max_events_per_day=1)])
def test_the_daily_limit_never_touches_events_that_already_exist(client, settings):
    event = create(client)
    assert post_event(client).status_code == 429

    assert send(client, event["eventCode"]).status_code == 201
    assert client.post(f"/api/events/{event['eventCode']}/verify", headers=presenter(event["presenterCode"])).status_code == 200


@pytest.mark.parametrize("settings", [make_settings(max_events_per_day=1)])
def test_replacing_the_creation_gate_does_not_remove_the_daily_limit(client, settings):
    client.app.dependency_overrides[events.creation_gate] = lambda: None
    create(client)

    assert post_event(client).status_code == 429


# --- performances per event -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("settings", [make_settings(max_performances_per_event=2)])
def test_a_performance_over_the_event_limit_is_refused_and_another_event_is_not_affected(client, settings):
    full, other = create(client), create(client)
    assert send(client, full["eventCode"]).status_code == 201
    assert send(client, full["eventCode"], name="Bia").status_code == 201

    refused = send(client, full["eventCode"], name="Caio")

    assert refused.status_code == 409 and refused.json()["detail"] == "i18n:event_full"
    assert send(client, other["eventCode"]).status_code == 201


# --- language-model calls per event ----------------------------------------------------------------------------------


class FakeOpenAI:
    """Counts the calls and answers with an empty JSON object, so the rule-based texts fill in."""

    def __init__(self):
        self.calls = 0
        message = SimpleNamespace(content="{}")
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))
        self._answer = SimpleNamespace(choices=[SimpleNamespace(message=message)])

    def _create(self, **kwargs):
        self.calls += 1
        return self._answer


@pytest.fixture
def openai(monkeypatch):
    fake = FakeOpenAI()
    monkeypatch.setattr(llm, "_openai", lambda: fake)
    return fake


def run_event(client, event):
    people(client, event)
    seed(client, event)
    assert start(client, event).status_code == 200
    return wait_for_run(client, event)


def llm_calls(code):
    return cypher("MATCH (e:Event {id: $c}) RETURN e.llmCalls AS n", c=code)[0]["n"]


@pytest.mark.parametrize("settings", [make_settings(openai_api_key="test", max_llm_calls_per_event=2)])
def test_an_event_that_used_up_its_llm_calls_gets_fallback_texts_and_a_notice(client, openai, settings):
    event = create(client)

    finished = run_event(client, event)

    assert finished["status"] == "done"
    assert finished["llmLimited"] is True
    assert openai.calls == 2 and llm_calls(event["eventCode"]) == 2
    assert cypher("MATCH (p:Performance {eventId: $c}) WHERE p.profileTitle IS NOT NULL AND NOT p.isBot RETURN count(p) AS n", c=event["eventCode"])[0]["n"] == 4


@pytest.mark.parametrize("settings", [make_settings(openai_api_key="test", max_llm_calls_per_event=2)])
def test_each_event_has_its_own_llm_budget(client, openai, settings):
    a, b = create(client), create(client)

    run_event(client, a)
    run_event(client, b)

    assert llm_calls(a["eventCode"]) == 2 and llm_calls(b["eventCode"]) == 2
    assert openai.calls == 4
    assert job(client, b)["llmLimited"] is True


@pytest.mark.parametrize("settings", [make_settings(openai_api_key="test", max_llm_calls_per_event=50)])
def test_an_event_within_its_budget_is_not_flagged(client, openai, settings):
    event = create(client)

    finished = run_event(client, event)

    assert finished["llmLimited"] is False
    assert openai.calls == llm_calls(event["eventCode"]) == 3


@pytest.mark.parametrize("settings", [make_settings(openai_api_key="test", max_llm_calls_per_event=2)])
def test_the_budget_lasts_across_runs(client, openai, settings):
    event = create(client)
    run_event(client, event)
    calls_after_first = openai.calls

    assert start(client, event).status_code == 200
    again = wait_for_run(client, event)

    assert openai.calls == calls_after_first == 2
    assert again["llmLimited"] is True


# --- AGA session: idle and total time -------------------------------------------------------------------------------


class Clocks:
    def __init__(self):
        self.mono = 1000.0
        self.wall = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def advance(self, minutes):
        self.mono += minutes * 60
        self.wall += timedelta(minutes=minutes)


@pytest.fixture
def settings():
    return make_settings(
        backend="aga", session_name="fp-cost", session_ttl_minutes=30, aga_max_total_minutes=240, aura_instance_id="fake1234"
    )


@pytest.fixture
def world(client, settings, monkeypatch):
    clocks, aura = Clocks(), FakeAura()
    aura.created = {}
    sessions = AgaSessions(lambda: aura, sleep=lambda s: None, clock=lambda: clocks.mono, wall=lambda: clocks.wall)
    monkeypatch.setattr(aga_sessions, "sessions", sessions)

    def open_session(code):
        sessions.get_or_create(code)
        aura.created[f"fp-cost-{code.lower()}"] = clocks.wall

    return SimpleNamespace(clocks=clocks, aura=aura, sessions=sessions, open=open_session)


def test_a_session_idle_for_longer_than_the_limit_is_ended_and_a_busy_one_is_not(world):
    world.open("AAAAAAAA")
    world.open("BBBBBBBB")
    world.clocks.advance(20)
    world.sessions.get_or_create("BBBBBBBB")  # B is used again
    world.clocks.advance(15)  # A idle 35 min, B idle 15

    ended = world.sessions.sweep()

    assert ended == ["AAAAAAAA"]
    assert world.aura.status["fp-cost-aaaaaaaa"] == "deleting"
    assert world.aura.status["fp-cost-bbbbbbbb"] == "ready"


def test_a_session_is_ended_after_the_total_time_even_if_it_is_in_use(world):
    world.open("AAAAAAAA")
    for _ in range(9):  # used every 30 min for 4 h 30: never idle
        world.clocks.advance(29)
        world.sessions.get_or_create("AAAAAAAA")

    ended = world.sessions.sweep()

    assert ended == ["AAAAAAAA"]


def test_a_session_inside_the_total_time_is_kept(world):
    world.open("AAAAAAAA")
    for _ in range(7):
        world.clocks.advance(29)
        world.sessions.get_or_create("AAAAAAAA")

    assert world.sessions.sweep() == []


def test_a_run_in_progress_is_never_cut_by_the_sweeper(world):
    world.open("AAAAAAAA")
    world.clocks.advance(300)

    with world.sessions.lease("AAAAAAAA"):
        assert world.sessions.sweep() == []
        assert world.aura.status["fp-cost-aaaaaaaa"] == "ready"
    assert world.sessions.sweep() == ["AAAAAAAA"]


def test_a_session_this_process_never_saw_is_also_ended_after_the_total_time(world):
    old, young = "fp-cost-cccccccc", "fp-cost-dddddddd"
    world.aura.status |= {old: "ready", young: "ready", "someone-else-eeeeeeee": "ready", "fp-cost-not an id": "ready"}
    world.aura.created |= {
        old: world.clocks.wall - timedelta(hours=5),
        young: world.clocks.wall - timedelta(hours=1),
        "someone-else-eeeeeeee": world.clocks.wall - timedelta(days=3),
        "fp-cost-not an id": world.clocks.wall - timedelta(days=3),
    }

    ended = world.sessions.sweep()

    assert ended == ["CCCCCCCC"]
    assert world.aura.status[old] == "deleting"
    assert world.aura.status[young] == "ready"
    assert world.aura.status["someone-else-eeeeeeee"] == "ready"
    assert world.aura.status["fp-cost-not an id"] == "ready"


def test_the_sweep_survives_aura_being_unreachable(world, monkeypatch):
    world.open("AAAAAAAA")
    monkeypatch.setattr(world.aura, "list", lambda: (_ for _ in ()).throw(ConnectionError("down")))
    world.clocks.advance(40)

    assert world.sessions.sweep() == ["AAAAAAAA"]  # the idle limit is ours, it needs no Aura listing


@pytest.mark.parametrize("settings", [make_settings(backend="aga", session_name="fp-cost", aga_sweep_seconds=1, aura_instance_id="fake1234")])
def test_the_janitor_thread_ends_old_sessions_by_itself(client, settings, monkeypatch):
    aura = FakeAura()
    aura.status["fp-cost-ffffffff"] = "ready"
    aura.created["fp-cost-ffffffff"] = datetime.now(timezone.utc) - timedelta(hours=9)
    sessions = AgaSessions(lambda: aura, sleep=lambda s: None)
    monkeypatch.setattr(aga_sessions, "sessions", sessions)

    sessions.start_janitor()
    try:
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and aura.status.get("fp-cost-ffffffff") == "ready":
            time.sleep(0.2)
    finally:
        sessions.stop_janitor()

    assert aura.status["fp-cost-ffffffff"] == "deleting"


def test_the_session_snapshot_tells_the_presenter_the_limits(client, world):
    world.open("AAAAAAAA")

    snapshot = world.sessions.snapshot("AAAAAAAA")

    assert snapshot["ttlMinutes"] == 30 and snapshot["maxTotalMinutes"] == 240 and snapshot["limit"] == 3
