"""One AGA session per Event, against a fake Aura (no network, no cost). See `fake_aga.py` for what is real."""

import time

import pyarrow
import pyarrow.flight
import pytest
from graphdatascience.error.feature_not_enabled import FeatureNotEnabledError
from graphdatascience.session import SessionStatusError
from graphdatascience.session.aura_api import AuraApiError

from app import aga_sessions
from app.aga_sessions import AgaSessions
from app.graph import EventScope

from .conftest import make_settings
from .fake_aga import FakeAura
from .test_events import MELODY, create, cypher, presenter
from .test_presenter import seed, state
from .test_runs import people, start, wait_for_run

PREFIX = "fp-test"


@pytest.fixture
def settings():
    return make_settings(backend="aga", session_name=PREFIX, session_ttl_minutes=30, max_aga_sessions=2, aura_instance_id="fake1234")


@pytest.fixture
def clock():
    class Clock:
        now = 0.0

        def __call__(self):
            return self.now

        def sleep(self, seconds):
            self.now += seconds

    return Clock()


@pytest.fixture
def aura(monkeypatch, clock):
    fake = FakeAura()
    monkeypatch.setattr(aga_sessions, "sessions", AgaSessions(lambda: fake, sleep=clock.sleep, clock=clock))
    return fake


def name_of(event):
    return f"{PREFIX}-{event['eventCode'].lower()}"


def ready_event(client):
    event = create(client)
    people(client, event)
    seed(client, event)
    return event


def run_to_end(client, event):
    assert start(client, event).status_code == 200
    return wait_for_run(client, event)


# --- two Events at once ---------------------------------------------------------------------------


def test_two_events_run_at_once_each_in_its_own_session_with_its_own_results(client, aura):
    a, b = ready_event(client), ready_event(client)

    assert start(client, a).status_code == 200 and start(client, b).status_code == 200
    done_a, done_b = wait_for_run(client, a), wait_for_run(client, b)

    assert done_a["status"] == done_b["status"] == "done", (done_a, done_b)
    assert done_a["backend"] == done_b["backend"] == "aga"
    assert done_a["simulated"] is False and done_b["simulated"] is False
    assert set(aura.gds) == {name_of(a), name_of(b)}
    for event in (a, b):
        code = event["eventCode"]
        projection = aura.gds[name_of(event)].projections[0]
        assert projection["events"] == {code}
        assert projection["params"] == {"eventId": code}
        body = state(client, event)
        assert body["hasResults"] and len(body["performances"]) == 10
        assert {t["id"].split("-")[0] for t in body["tribes"]} == {code}
    assert cypher("MATCH (t:Tribe) RETURN count(DISTINCT t.eventId) AS n")[0]["n"] == 2


def test_the_projection_never_carries_another_events_nodes(client, aura):
    a, b = ready_event(client), ready_event(client)
    run_to_end(client, a)

    projection = aura.gds[name_of(a)].projections[0]

    assert projection["events"] == {a["eventCode"]}
    assert b["eventCode"] not in projection["events"]
    mine = cypher("MATCH (p:Performance {eventId: $e}) RETURN id(p) AS id", e=a["eventCode"])
    assert projection["performances"] == sorted(r["id"] for r in mine)


def test_the_session_is_reused_by_the_next_run_of_the_same_event(client, aura):
    event = ready_event(client)

    run_to_end(client, event)
    run_to_end(client, event)

    assert len(aura.create_calls) == 1
    assert aura.delete_calls == []


def test_the_projection_is_dropped_after_the_run_and_after_a_failure(client, aura):
    event = ready_event(client)
    run_to_end(client, event)
    gds = aura.gds[name_of(event)]
    assert gds.dropped == [gds.projections[0]["name"]]

    aura.gds_failures.append(ValueError("boom"))
    failed = run_to_end(client, event)

    assert failed["status"] == "error"
    assert len(gds.dropped) == 2


def test_the_session_is_created_with_the_configured_memory_ttl_and_name(client, aura):
    event = ready_event(client)

    run_to_end(client, event)

    call = aura.create_calls[0]
    assert call["session_name"] == name_of(event)
    assert call["ttl"].total_seconds() == 30 * 60
    assert call["db_connection"].aura_instance_id == "fake1234"
    assert call["arrow_client_options"]["call_timeout"] > 0


def test_knn_uses_a_delta_threshold_inside_the_documented_range(client, aura):
    event = ready_event(client)
    run_to_end(client, event)

    for call in aura.gds[name_of(event)].knn_calls:
        assert 0 < call["delta_threshold"] <= 1


def test_a_performance_saved_during_a_run_waits_for_the_next_run(client, aura, monkeypatch):
    event = ready_event(client)
    read = EventScope.fetch_performances
    late: dict[str, str] = {}

    def read_then_an_echo_arrives(scope):
        rows = read(scope)
        late.setdefault("id", scope.add_performance("Late", MELODY, is_bot=True))
        return rows

    with monkeypatch.context() as patch:
        patch.setattr(EventScope, "fetch_performances", read_then_an_echo_arrives)
        finished = run_to_end(client, event)

    assert finished["status"] == "done", finished
    links = "MATCH (:Performance {id: $id})-[r:IN_TRIBE|SIMILAR_TO]-() RETURN count(r) AS n"
    assert cypher(links, id=late["id"])[0]["n"] == 0

    assert run_to_end(client, event)["status"] == "done"
    assert cypher(links, id=late["id"])[0]["n"] > 0


# --- the cap -----------------------------------------------------------------------------------------


def test_a_third_event_is_refused_while_two_sessions_are_alive(client, aura):
    a, b, c = ready_event(client), ready_event(client), ready_event(client)
    assert run_to_end(client, a)["status"] == "done"
    assert run_to_end(client, b)["status"] == "done"

    refused = run_to_end(client, c)

    assert refused["status"] == "error" and refused["error"] == "i18n:aga_limit_reached"
    assert name_of(c) not in aura.status
    assert state(client, c)["hasResults"] is False


def test_the_cap_counts_sessions_that_exist_in_aura_even_if_this_process_forgot_them(client, aura):
    aura.status[f"{PREFIX}-zzzzzzzz"] = "ready"
    aura.status[f"{PREFIX}-yyyyyyyy"] = "ready"
    event = ready_event(client)

    refused = run_to_end(client, event)

    assert refused["error"] == "i18n:aga_limit_reached"


def test_sessions_of_other_projects_do_not_count(client, aura):
    aura.status["somebody-else-1"] = "ready"
    aura.status["somebody-else-2"] = "ready"
    aura.status["somebody-else-3"] = "ready"
    event = ready_event(client)

    assert run_to_end(client, event)["status"] == "done"


def test_releasing_a_session_frees_its_slot(client, aura):
    a, b, c = ready_event(client), ready_event(client), ready_event(client)
    run_to_end(client, a)
    run_to_end(client, b)
    assert run_to_end(client, c)["error"] == "i18n:aga_limit_reached"

    assert aga_sessions.sessions.release(a["eventCode"]) is True
    aura.list()
    aura.list()

    assert run_to_end(client, c)["status"] == "done"


def test_the_same_event_does_not_count_against_itself(client, aura):
    a, b = ready_event(client), ready_event(client)
    run_to_end(client, a)
    run_to_end(client, b)

    assert run_to_end(client, a)["status"] == "done"


# --- repair ------------------------------------------------------------------------------------------


def test_a_failed_session_is_deleted_and_recreated_only_after_aura_finished_deleting(client, aura):
    event = ready_event(client)
    name = name_of(event)
    aura.status[name] = "failed"
    aura.create_failures.append(SessionStatusError([]))

    assert run_to_end(client, event)["status"] == "done"

    assert aura.delete_calls == [name]
    # first attempt met the failed session; the second found the name free (the async delete had finished)
    assert aura.status_at_create == ["failed", None]


def test_expired_text_from_the_client_triggers_one_repair(client, aura):
    event = ready_event(client)
    aura.create_failures.append(RuntimeError("Session not found -- please retry"))

    assert run_to_end(client, event)["status"] == "done"
    assert len(aura.create_calls) == 2 and aura.delete_calls == [name_of(event)]


def test_memory_or_ttl_mismatch_with_a_live_session_is_repaired(client, aura):
    event = ready_event(client)
    aura.create_failures.append(ValueError("Session already exists with different configuration"))

    assert run_to_end(client, event)["status"] == "done"
    assert aura.delete_calls == [name_of(event)]


def test_a_session_that_expired_between_runs_is_recreated(client, aura):
    event = ready_event(client)
    run_to_end(client, event)
    aura.expire(name_of(event))

    assert run_to_end(client, event)["status"] == "done"
    assert len(aura.create_calls) == 2


def test_a_session_that_dies_during_a_run_is_recreated_and_the_run_is_repeated_once(client, aura):
    event = ready_event(client)
    aura.gds_failures.append(SessionStatusError([]))

    finished = run_to_end(client, event)

    assert finished["status"] == "done" and finished["simulated"] is False
    assert len(aura.create_calls) == 2


def test_a_session_that_keeps_dying_fails_the_run_instead_of_looping(client, aura):
    event = ready_event(client)
    aura.gds_failures.extend([SessionStatusError([]), SessionStatusError([])])

    finished = run_to_end(client, event)

    assert finished["status"] == "error" and finished["error"] == "i18n:aga_session_failed"


def test_a_delete_that_never_finishes_is_reported_not_waited_on_forever(client, aura):
    event = ready_event(client)
    aura.status[name_of(event)] = "failed"
    aura.never_deletes = True
    aura.create_failures.append(SessionStatusError([]))

    finished = run_to_end(client, event)

    assert finished["error"] == "i18n:aga_delete_timeout"


# --- typed errors become clear messages, never NumPy ------------------------------------------------------


ERRORS = [
    (FeatureNotEnabledError("x"), "i18n:aga_feature_not_enabled"),
    (SessionStatusError([]), "i18n:aga_session_failed"),
    (AuraApiError("denied", 401), "i18n:aura_credentials_invalid"),
    (AuraApiError("denied", 403), "i18n:aura_credentials_invalid"),
    (AuraApiError("slow down", 429), "i18n:aura_rate_limited"),
    (AuraApiError("oops", 500), "i18n:aura_api_error"),
    (pyarrow.ArrowInvalid("bad parameter"), "i18n:aga_parameter_rejected"),
    (pyarrow.flight.FlightCancelledError("Arrow process 'FASTPATH' was aborted"), "i18n:aga_job_aborted"),
    (pyarrow.flight.FlightTimedOutError("Deadline Exceeded"), "i18n:aga_unreachable"),
    (ConnectionError("down"), "i18n:aga_unreachable"),
    (KeyError("whatever"), "i18n:aga_unknown"),
]


@pytest.mark.parametrize("error,key", ERRORS, ids=[k for _, k in ERRORS])
def test_error_key_maps_each_typed_error(error, key):
    assert aga_sessions.error_key(error) == key


@pytest.mark.parametrize("error,key", [e for e in ERRORS if not isinstance(e[0], SessionStatusError)], ids=lambda v: v if isinstance(v, str) else type(v).__name__)
def test_a_failure_inside_the_session_reaches_the_stage_as_a_key_and_writes_nothing(client, aura, error, key):
    event = ready_event(client)
    aura.gds_failures.append(error)

    finished = run_to_end(client, event)

    assert finished["status"] == "error" and finished["error"] == key
    assert finished["simulated"] is False and finished["backend"] == "aga"
    assert state(client, event)["hasResults"] is False
    assert cypher("MATCH (t:Tribe) RETURN count(t) AS n")[0]["n"] == 0


def test_a_failure_to_create_the_session_reaches_the_stage_as_a_key(client, aura):
    event = ready_event(client)
    aura.create_failures.append(AuraApiError("no", 403))

    finished = run_to_end(client, event)

    assert finished["error"] == "i18n:aura_credentials_invalid"


def test_the_raw_error_text_never_reaches_the_client(client, aura):
    event = ready_event(client)
    aura.gds_failures.append(RuntimeError("secret-host.example.com refused password hunter2"))

    finished = run_to_end(client, event)

    assert "hunter2" not in str(finished) and "secret-host" not in str(finished)


def test_without_aura_credentials_the_error_says_so(client, monkeypatch):
    monkeypatch.setattr(aga_sessions, "sessions", AgaSessions())
    event = ready_event(client)

    finished = run_to_end(client, event)

    assert finished["error"] == "i18n:aura_not_configured"


@pytest.mark.parametrize("settings", [make_settings(backend="aga", session_name=PREFIX, aura_instance_id=None)])
def test_without_the_aura_instance_id_the_error_says_so_and_nothing_is_created(client, aura):
    event = ready_event(client)

    finished = run_to_end(client, event)

    assert finished["error"] == "i18n:aura_instance_missing"
    assert aura.create_calls == []


# --- ids that reach a name or a query ------------------------------------------------------------------------


@pytest.mark.parametrize("bad", ["", "abc", "ABCDEFG!", "ABCDEFGHI", "ABCD EFG", "ABCDEFG'", "abcdefgh", "0123OIl1"])
def test_only_event_codes_become_session_or_graph_names(bad):
    from app import fastpath_aga

    with pytest.raises(ValueError):
        AgaSessions(lambda: None).name_for(bad)
    with pytest.raises(ValueError):
        fastpath_aga.graph_name(bad)


# --- the Presenter's routes ----------------------------------------------------------------------------------


def url(event, suffix):
    return f"/api/events/{event['eventCode']}/session{suffix}"


def test_session_routes_need_the_presenter_code(client, aura):
    event, other = create(client), create(client)

    for method, suffix in (("get", ""), ("post", "/warmup"), ("delete", "")):
        assert getattr(client, method)(url(event, suffix)).status_code == 403
        assert getattr(client, method)(url(event, suffix), headers=presenter(other["presenterCode"])).status_code == 403


def test_the_old_global_session_routes_are_gone(client):
    assert client.post("/api/session/warmup").status_code in (404, 405)
    assert client.delete("/api/session").status_code in (404, 405)


def test_warmup_creates_the_session_and_the_status_follows(client, aura):
    event = create(client)

    response = client.post(url(event, "/warmup"), headers=presenter(event["presenterCode"]))
    assert response.status_code == 200

    deadline = time.monotonic() + 10
    body = {}
    while time.monotonic() < deadline:
        body = client.get(url(event, ""), headers=presenter(event["presenterCode"])).json()
        if body["status"] == "ready":
            break
        time.sleep(0.05)
    assert body["status"] == "ready" and body["limit"] == 2 and body["ttlMinutes"] == 30
    assert name_of(event) in aura.status


def test_ending_the_session_deletes_it_in_aura(client, aura):
    event = ready_event(client)
    run_to_end(client, event)

    response = client.delete(url(event, ""), headers=presenter(event["presenterCode"]))

    assert response.json() == {"deleted": True}
    assert aura.status[name_of(event)] == "deleting" or name_of(event) not in aura.status
    assert client.get(url(event, ""), headers=presenter(event["presenterCode"])).json()["status"] == "idle"


def test_a_session_found_gone_in_the_background_is_shown_as_idle(client, aura, clock):
    event = ready_event(client)
    run_to_end(client, event)
    aura.expire(name_of(event))
    clock.now += 31

    client.get(url(event, ""), headers=presenter(event["presenterCode"]))
    deadline = time.monotonic() + 5
    status = "ready"
    while time.monotonic() < deadline and status == "ready":
        time.sleep(0.05)
        status = client.get(url(event, ""), headers=presenter(event["presenterCode"])).json()["status"]

    assert status == "idle"


def test_the_health_route_no_longer_exposes_a_global_session(client):
    body = client.get("/api/health").json()

    assert "session" not in body
    assert body["agaConfigured"] in (True, False)
