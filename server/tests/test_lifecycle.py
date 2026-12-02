"""An Event opens, closes, reopens and expires. Everything over HTTP against the throwaway Neo4j."""

import pytest

from app import aga_sessions, graph, lifecycle, runs
from app.aga_sessions import AgaSessions

from .conftest import make_settings
from .fake_aga import FakeAura
from .test_events import MELODY, create, cypher, presenter
from .test_performances import send
from .test_presenter import seed, state
from .test_runs import job, people, start, wait_for_run


def headers(event):
    return presenter(event["presenterCode"])


def close(client, event, **kw):
    return client.post(f"/api/events/{event['eventCode']}/close", headers=kw.get("headers", headers(event)))


def reopen(client, event, **kw):
    return client.post(f"/api/events/{event['eventCode']}/reopen", headers=kw.get("headers", headers(event)))


def status_of(code):
    return cypher("MATCH (e:Event {id: $c}) RETURN e.status AS s", c=code)[0]["s"]


def age(code, days):
    """Pretends nobody touched the Event for `days` days."""
    cypher("MATCH (e:Event {id: $c}) SET e.lastActivityAt = datetime() - duration({days: $d})", c=code, d=days)


def counts(code):
    found = {
        label: cypher(f"MATCH (n:{label} {{eventId: $c}}) RETURN count(n) AS n", c=code)[0]["n"]
        for label in ("NoteEvent", "Performance", "Tribe")
    }
    found["Event"] = cypher("MATCH (e:Event {id: $c}) RETURN count(e) AS n", c=code)[0]["n"]
    return found


def notes_count():
    return cypher("MATCH (n:Note) RETURN count(n) AS n")[0]["n"]


def last_activity_age_days(code):
    return cypher("MATCH (e:Event {id: $c}) RETURN duration.inDays(e.lastActivityAt, datetime()).days AS d", c=code)[0]["d"]


@pytest.fixture
def ran(client):
    event = create(client)
    ids = people(client, event)
    seed(client, event)
    assert start(client, event).status_code == 200
    assert wait_for_run(client, event)["status"] == "done"
    return event, ids


# --- closing -----------------------------------------------------------------------------------------


def test_closing_marks_the_event_and_refuses_new_performances(client):
    event = create(client)
    assert send(client, event["eventCode"]).status_code == 201

    response = close(client, event)

    assert response.status_code == 200 and response.json() == {"status": "closed"}
    assert status_of(event["eventCode"]) == "closed"
    assert client.get(f"/api/events/{event['eventCode']}").json()["status"] == "closed"
    refused = send(client, event["eventCode"], name="Bia")
    assert refused.status_code == 409 and refused.json()["detail"] == "i18n:event_closed"


def test_the_participant_still_reads_their_own_result_after_the_event_closed(ran, client):
    event, ids = ran
    close(client, event)

    response = client.get(f"/api/events/{event['eventCode']}/performances/{ids['Ana']}/result")

    assert response.status_code == 200
    assert response.json()["tribeName"]


def test_a_closed_event_keeps_its_performances_and_results(ran, client):
    event, _ = ran
    before = state(client, event)

    close(client, event)

    after = state(client, event)
    assert after["hasResults"] is True
    assert len(after["performances"]) == len(before["performances"])
    assert after["eventStatus"] == "closed" and before["eventStatus"] == "open"


def test_closing_twice_is_fine(client):
    event = create(client)

    assert close(client, event).status_code == 200
    assert close(client, event).status_code == 200


def test_a_closed_event_does_not_run_seed_reset_or_warm_up(client):
    event = create(client)
    close(client, event)
    base = f"/api/events/{event['eventCode']}"

    for suffix, body in (("/run", {}), ("/seed", {"perArchetype": 1}), ("/reset", {"keepBots": True}), ("/session/warmup", {})):
        response = client.post(base + suffix, headers=headers(event), json=body)
        assert response.status_code == 409 and response.json()["detail"] == "i18n:event_closed", suffix


def test_the_presenter_can_still_open_the_stage_of_a_closed_event(client):
    event = create(client)
    close(client, event)
    base = f"/api/events/{event['eventCode']}"

    assert client.post(f"{base}/verify", headers=headers(event)).json()["status"] == "closed"
    assert client.get(f"{base}/lobby", headers=headers(event)).status_code == 200
    assert client.get(f"{base}/state", headers=headers(event)).status_code == 200


def test_closing_needs_the_presenter_code(client):
    event, other = create(client), create(client)

    assert close(client, event, headers={}).status_code == 403
    assert close(client, event, headers=headers(other)).status_code == 403
    assert status_of(event["eventCode"]) == "open"


def test_closing_is_refused_while_a_run_is_in_progress(client, monkeypatch):
    event = create(client)
    monkeypatch.setattr(runs, "get", lambda code: {"status": "running"})

    response = close(client, event)

    assert response.status_code == 409 and response.json()["detail"] == "i18n:run_in_progress"
    assert status_of(event["eventCode"]) == "open"


def test_closing_forgets_the_run_record(ran, client):
    event, _ = ran
    assert job(client, event)["status"] == "done"

    close(client, event)

    assert job(client, event)["status"] == "idle"


@pytest.mark.parametrize("settings", [make_settings(backend="aga", session_name="fp-life", aura_instance_id="fake1234")])
def test_closing_ends_the_aga_session_of_that_event_only(client, monkeypatch, settings):
    fake = FakeAura()
    monkeypatch.setattr(aga_sessions, "sessions", AgaSessions(lambda: fake, sleep=lambda s: None))
    a, b = create(client), create(client)
    for event in (a, b):
        people(client, event)
        seed(client, event)
        assert start(client, event).status_code == 200
        assert wait_for_run(client, event)["status"] == "done"
    name_a, name_b = f"fp-life-{a['eventCode'].lower()}", f"fp-life-{b['eventCode'].lower()}"
    assert set(fake.status) == {name_a, name_b}

    close(client, a)

    assert fake.status[name_a] == "deleting"
    assert fake.status[name_b] == "ready"
    assert client.get(f"/api/events/{a['eventCode']}/session", headers=headers(a)).json()["status"] == "idle"


# --- reopening ---------------------------------------------------------------------------------------


def test_reopening_needs_both_codes(client):
    event, other = create(client), create(client)
    close(client, event)

    assert reopen(client, event, headers={}).status_code == 403
    assert reopen(client, event, headers=headers(other)).status_code == 403
    assert reopen(client, event, headers=presenter("AAAA-AAAA-AAAA")).status_code == 403
    assert status_of(event["eventCode"]) == "closed"
    assert client.post("/api/events/ZZZZZZZZ/reopen", headers=headers(event)).status_code == 403


def test_a_reopened_event_takes_new_performances_and_keeps_the_old_ones(ran, client):
    event, ids = ran
    before = state(client, event)
    close(client, event)

    assert reopen(client, event).json() == {"status": "open"}

    assert send(client, event["eventCode"], name="Eva").status_code == 201
    after = state(client, event)
    assert len(after["performances"]) == len(before["performances"]) + 1
    assert after["hasResults"] is True
    assert {p["id"] for p in before["performances"]} <= {p["id"] for p in after["performances"]}
    assert after["eventStatus"] == "open"
    assert client.get(f"/api/events/{event['eventCode']}/performances/{ids['Ana']}/result").status_code == 200


def test_after_reopening_the_run_recalculates_with_the_new_participants(ran, client):
    event, _ = ran
    close(client, event)
    reopen(client, event)
    send(client, event["eventCode"], name="Eva", notes=MELODY + [{"t": 500, "code": 1}])

    assert start(client, event).status_code == 200
    assert wait_for_run(client, event)["status"] == "done"

    body = state(client, event)
    assert len(body["performances"]) == 11
    assert all(p["x_full"] is not None for p in body["performances"])


def test_reopening_an_open_event_is_fine(client):
    event = create(client)

    assert reopen(client, event).status_code == 200
    assert status_of(event["eventCode"]) == "open"


# --- the 90 days -----------------------------------------------------------------------------------------


def test_sending_a_performance_restarts_the_90_days(client):
    event = create(client)
    age(event["eventCode"], 80)

    send(client, event["eventCode"])

    assert last_activity_age_days(event["eventCode"]) == 0


def test_opening_the_stage_restarts_the_90_days(client):
    event = create(client)
    age(event["eventCode"], 80)

    client.post(f"/api/events/{event['eventCode']}/verify", headers=headers(event))

    assert last_activity_age_days(event["eventCode"]) == 0


def test_running_restarts_the_90_days(client):
    event = create(client)
    people(client, event)
    age(event["eventCode"], 80)

    start(client, event)
    wait_for_run(client, event)

    assert last_activity_age_days(event["eventCode"]) == 0


def test_reopening_restarts_the_90_days(client):
    event = create(client)
    close(client, event)
    age(event["eventCode"], 80)

    reopen(client, event)

    assert last_activity_age_days(event["eventCode"]) == 0


def test_closing_does_not_restart_the_90_days(client):
    event = create(client)
    age(event["eventCode"], 80)

    close(client, event)

    assert last_activity_age_days(event["eventCode"]) == 80


# --- expired ---------------------------------------------------------------------------------------------


def test_an_expired_event_answers_like_one_that_never_existed(client):
    event = create(client)
    age(event["eventCode"], 91)
    code = event["eventCode"]

    public = client.get(f"/api/events/{code}")
    never = client.get("/api/events/ZZZZZZZZ")
    assert (public.status_code, public.json()) == (never.status_code, never.json()) == (404, {"detail": "i18n:event_not_found"})
    sent = send(client, code)
    assert sent.status_code == 404 and sent.json()["detail"] == "i18n:event_not_found"
    for path in ("verify", "close", "reopen", "run"):
        response = client.post(f"/api/events/{code}/{path}", headers=headers(event))
        assert response.status_code == 403 and response.json()["detail"] == "i18n:presenter_code_invalid", path


def test_a_wrong_code_an_unknown_event_and_an_expired_one_look_the_same(client):
    event, other = create(client), create(client)
    age(other["eventCode"], 100)
    answers = {
        (r.status_code, r.json()["detail"])
        for r in (
            client.post(f"/api/events/{event['eventCode']}/verify", headers=presenter("AAAA-AAAA-AAAA")),
            client.post("/api/events/ZZZZZZZZ/verify", headers=headers(event)),
            client.post(f"/api/events/{other['eventCode']}/verify", headers=headers(other)),
        )
    }

    assert answers == {(403, "i18n:presenter_code_invalid")}


def test_an_event_just_inside_the_90_days_is_still_alive(client):
    event = create(client)
    age(event["eventCode"], 89)

    assert client.get(f"/api/events/{event['eventCode']}").status_code == 200
    assert client.post(f"/api/events/{event['eventCode']}/verify", headers=headers(event)).status_code == 200


# --- the lazy cleanup --------------------------------------------------------------------------------------


def test_creating_an_event_deletes_the_expired_ones_completely(ran, client):
    event, _ = ran
    code = event["eventCode"]
    assert all(v > 0 for v in counts(code).values())
    age(code, 91)

    create(client)

    assert counts(code) == {"NoteEvent": 0, "Performance": 0, "Tribe": 0, "Event": 0}
    assert cypher("MATCH (n {eventId: $c}) RETURN count(n) AS n", c=code)[0]["n"] == 0


def test_the_cleanup_never_touches_note_or_another_presenters_event(ran, client):
    expired, _ = ran
    other = create(client)
    people(client, other)
    seed(client, other)
    start(client, other)
    wait_for_run(client, other)
    stale_but_alive = create(client)
    send(client, stale_but_alive["eventCode"])
    age(expired["eventCode"], 91)
    age(stale_but_alive["eventCode"], 89)
    before = {c: counts(c) for c in (other["eventCode"], stale_but_alive["eventCode"])}
    notes = notes_count()
    assert notes > 0

    create(client)

    assert {c: counts(c) for c in before} == before
    assert notes_count() == notes
    assert client.post(f"/api/events/{other['eventCode']}/verify", headers=headers(other)).status_code == 200


def test_the_cleanup_leaves_legacy_nodes_without_an_event_alone(client):
    cypher("CREATE (:NoteEvent {t: 1, noteCode: 1, seq: 0, perfId: 'old'}), (:Performance {id: 'old'}), (:Tribe {id: 'old'})")
    old = create(client)
    age(old["eventCode"], 91)

    create(client)

    assert cypher("MATCH (n) WHERE n.eventId IS NULL AND (n:NoteEvent OR n:Performance OR n:Tribe) RETURN count(n) AS n")[0]["n"] == 3


@pytest.mark.parametrize("settings", [make_settings(purge_batch_size=3)])
def test_a_big_event_is_deleted_in_small_batches(client, settings):
    event = create(client)
    people(client, event)
    seed(client, event)
    code = event["eventCode"]
    assert counts(code)["NoteEvent"] > 3 * 5
    age(code, 91)

    create(client)

    assert counts(code) == {"NoteEvent": 0, "Performance": 0, "Tribe": 0, "Event": 0}


@pytest.mark.parametrize("settings", [make_settings(purge_max_events=1)])
def test_one_cleanup_deletes_at_most_a_few_events(client, settings):
    old = [create(client) for _ in range(3)]
    for e in old:
        age(e["eventCode"], 91)

    create(client)
    left_after_one = sum(counts(e["eventCode"])["Event"] for e in old)
    create(client)
    left_after_two = sum(counts(e["eventCode"])["Event"] for e in old)

    assert (left_after_one, left_after_two) == (2, 1)


def test_the_oldest_expired_event_goes_first(client):
    older, newer = create(client), create(client)
    age(older["eventCode"], 200)
    age(newer["eventCode"], 100)

    assert graph.expired_event_ids(90, 1) == [older["eventCode"]]
    assert graph.expired_event_ids(90, 5) == [older["eventCode"], newer["eventCode"]]


def test_a_failing_cleanup_never_stops_an_event_from_being_created(client, monkeypatch):
    def boom(days, limit):
        raise RuntimeError("database hiccup")

    monkeypatch.setattr(graph, "expired_event_ids", boom)

    response = client.post("/api/events", json={"title": "Mesmo assim"})

    assert response.status_code == 201
    assert lifecycle.cleanup_expired() == 0


def test_the_cleanup_ends_the_aga_session_of_an_expired_event(client, monkeypatch):
    released = []
    monkeypatch.setattr(aga_sessions.sessions, "release", lambda code: released.append(code) or True)
    event = create(client)
    age(event["eventCode"], 91)

    create(client)

    assert event["eventCode"] in released


# --- routes ------------------------------------------------------------------------------------------------


def test_close_and_reopen_are_presenter_routes(client):
    from app.policy import route_policies

    policies = route_policies(client.app)

    assert policies[("POST", "/api/events/{code}/close")] == "presenter"
    assert policies[("POST", "/api/events/{code}/reopen")] == "presenter"
