"""A FastPath run belongs to one Event: it needs the Presenter code, runs one at a time, and never mixes Events."""

import threading
import time

import pytest

from app import runs
from app.graph import EventScope

from .test_events import MELODY, create, cypher, presenter
from .test_performances import send
from .test_presenter import seed, state


def start(client, event):
    return client.post(f"/api/events/{event['eventCode']}/run", headers=presenter(event["presenterCode"]))


def job(client, event):
    return client.get(f"/api/events/{event['eventCode']}/job", headers=presenter(event["presenterCode"])).json()


def wait_for_run(client, event, timeout=90):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        current = job(client, event)
        if current["status"] in ("done", "error"):
            return current
        time.sleep(0.2)
    raise AssertionError("the run did not finish")


def people(client, event, names=("Ana", "Bia", "Caio", "Davi")):
    ids = {}
    for index, name in enumerate(names):
        notes = [{"t": i * (90 + index * 40), "code": (i * (index + 2)) % 8} for i in range(8)]
        ids[name] = send(client, event["eventCode"], name=name, notes=notes).json()["id"]
    return ids


@pytest.fixture
def ran(client):
    """An Event with people and Echoes, after one run."""
    event = create(client)
    ids = people(client, event)
    seed(client, event)
    assert start(client, event).status_code == 200
    finished = wait_for_run(client, event)
    assert finished["status"] == "done", finished
    return event, ids


# --- who may run -----------------------------------------------------------------------------------


def test_only_the_presenter_may_start_or_read_a_run(client):
    event, other = create(client), create(client)

    for method, suffix in (("post", "run"), ("get", "job")):
        url = f"/api/events/{event['eventCode']}/{suffix}"
        assert getattr(client, method)(url).status_code == 403
        assert getattr(client, method)(url, headers=presenter(other["presenterCode"])).status_code == 403


def test_the_old_global_run_and_job_routes_are_gone(client):
    assert client.post("/api/run").status_code in (404, 405)
    assert client.get("/api/job").status_code in (404, 405)


# --- the run itself ----------------------------------------------------------------------------------


def test_a_run_with_too_few_melodies_fails_with_a_clear_message(client):
    event = create(client)
    send(client, event["eventCode"])

    start(client, event)
    finished = wait_for_run(client, event)

    assert finished["status"] == "error"
    assert finished["error"] == "i18n:min_melodies"
    assert state(client, event)["hasResults"] is False


def test_a_run_writes_echoes_and_tribes_for_the_event(ran, client):
    event, _ = ran
    body = state(client, event)

    assert body["hasResults"] is True
    assert body["tribes"] and body["similar"]
    assert body["job"]["status"] == "done"
    placed = [p for p in body["performances"] if p["x_full"] is not None]
    assert len(placed) == len(body["performances"]) == 10
    assert all(p["tribe_full"] and p["tribe_notes"] for p in placed)


def test_the_run_is_marked_as_a_simulation_whenever_numpy_runs(ran, client):
    event, _ = ran

    current = job(client, event)

    assert current["backend"] == "numpy"
    assert current["simulated"] is True


def test_tribes_are_unique_per_event_and_carry_their_own_properties(ran, client):
    event, _ = ran
    code = event["eventCode"]

    tribes = cypher("MATCH (t:Tribe) RETURN t.id AS id, t.eventId AS e, t.mode AS mode, t.index AS idx")

    assert tribes and {t["e"] for t in tribes} == {code}
    assert all(t["id"] == f"{code}-{t['mode']}-{t['idx']}" for t in tribes)
    assert {t["mode"] for t in tribes} == {"full", "notes"}
    assert cypher("MATCH (t:Tribe) WHERE t.memberIds IS NOT NULL RETURN count(t) AS n")[0]["n"] == 0


def test_a_performance_points_at_a_tribe_of_its_own_event(ran, client):
    event, _ = ran

    rows = cypher(
        "MATCH (p:Performance)-[:IN_TRIBE {mode: 'full'}]->(t:Tribe) RETURN p.eventId AS pe, t.eventId AS te, p.tribe_full AS tid, t.id AS id"
    )

    assert len(rows) == 10
    assert all(r["pe"] == r["te"] == event["eventCode"] and r["tid"] == r["id"] for r in rows)


def test_the_participant_sees_their_own_echo_and_tribe_after_the_run(ran, client):
    event, ids = ran

    result = client.get(f"/api/events/{event['eventCode']}/performances/{ids['Ana']}/result").json()

    assert result["profileTitle"] and result["profileText"]
    assert result["tribeName"] and result["tribeId"].startswith(event["eventCode"])
    assert result["soulmate"]
    assert 0 <= result["score"] <= 1


def test_the_participant_can_listen_to_their_soulmate(ran, client):
    event, ids = ran

    result = client.get(f"/api/events/{event['eventCode']}/performances/{ids['Ana']}/result").json()

    mate = cypher(
        """
        MATCH (:Performance {id: $id})-[:SIMILAR_TO {mode: 'full', rank: 1}]->(m:Performance)
        MATCH (e:NoteEvent {perfId: m.id})
        WITH e ORDER BY e.seq
        RETURN collect({t: e.t, code: e.noteCode}) AS notes
        """,
        id=ids["Ana"],
    )[0]["notes"]
    assert mate and result["soulmateNotes"] == mate


def test_a_run_counts_as_activity(client):
    event = create(client)
    before = cypher("MATCH (e:Event {id: $e}) RETURN e.lastActivityAt AS at", e=event["eventCode"])[0]["at"]

    start(client, event)
    wait_for_run(client, event)

    after = cypher("MATCH (e:Event {id: $e}) RETURN e.lastActivityAt AS at", e=event["eventCode"])[0]["at"]
    assert after.to_native() > before.to_native()


# --- isolation --------------------------------------------------------------------------------------


def test_two_events_run_at_the_same_time_without_mixing(client):
    first, second = create(client), create(client)
    for event in (first, second):
        people(client, event)
        seed(client, event)

    assert start(client, first).status_code == 200
    assert start(client, second).status_code == 200
    assert wait_for_run(client, first)["status"] == "done"
    assert wait_for_run(client, second)["status"] == "done"

    for event in (first, second):
        body = state(client, event)
        mine = {p["id"] for p in body["performances"]}
        assert len(mine) == 10
        assert {t["id"].split("-")[0] for t in body["tribes"]} == {event["eventCode"]}
        assert {s["source"] for s in body["similar"]} <= mine and {s["target"] for s in body["similar"]} <= mine
    assert cypher("MATCH (a)-[s:SIMILAR_TO]->(b) WHERE a.eventId <> b.eventId RETURN count(s) AS n")[0]["n"] == 0


def test_the_run_of_one_event_leaves_the_results_of_another_alone(ran, client):
    done, _ = ran
    other = create(client)
    people(client, other)
    before = state(client, done)

    start(client, other)
    wait_for_run(client, other)

    after = state(client, done)
    assert after["tribes"] == before["tribes"]
    assert [p["tribe_full"] for p in after["performances"]] == [p["tribe_full"] for p in before["performances"]]


def test_the_job_of_one_event_is_not_shown_for_another(ran, client):
    event, _ = ran
    other = create(client)

    assert job(client, other)["status"] == "idle"
    assert job(client, event)["status"] == "done"


def test_the_node_id_map_only_covers_the_event(client):
    first, second = create(client), create(client)
    mine = send(client, first["eventCode"]).json()["id"]
    send(client, second["eventCode"])

    mapping = EventScope(first["eventCode"]).node_id_map()

    assert list(mapping.values()) == [mine]


# --- one run at a time --------------------------------------------------------------------------------


@pytest.fixture
def slow_run(monkeypatch):
    """Runs that wait until released, so the test controls how long they stay 'running'."""
    gate = threading.Event()
    started = threading.Event()

    def fake(scope, job_record):
        started.set()
        gate.wait(10)

    monkeypatch.setattr(runs, "_execute", fake)
    yield gate, started
    gate.set()


def test_a_second_run_of_the_same_event_is_refused_clearly(client, slow_run):
    gate, started = slow_run
    event = create(client)
    assert start(client, event).status_code == 200
    assert started.wait(5)

    second = start(client, event)

    assert second.status_code == 409
    assert second.json()["detail"] == "i18n:run_in_progress"
    assert job(client, event)["status"] == "running"
    gate.set()
    assert wait_for_run(client, event)["status"] == "done"
    assert start(client, event).status_code == 200


def test_another_event_may_run_while_one_is_running(client, slow_run):
    gate, started = slow_run
    first, second = create(client), create(client)
    assert start(client, first).status_code == 200
    assert started.wait(5)

    assert start(client, second).status_code == 200
    assert job(client, first)["status"] == "running" and job(client, second)["status"] == "running"
    gate.set()


# --- the engine ------------------------------------------------------------------------------------------


def test_results_are_written_atomically(ran, client):
    event, ids = ran
    scope = EventScope(event["eventCode"])
    before = state(client, event)
    clash = {"id": f"{event['eventCode']}-full-99", "mode": "full", "index": 99, "memberIds": []}

    with pytest.raises(Exception):
        scope.write_results([{"id": ids["Ana"], "props": {"originality": 12345}}], [clash, clash], [])

    after = state(client, event)
    assert after["tribes"] == before["tribes"]
    assert after["similar"] == before["similar"]
    assert [p["originality"] for p in after["performances"]] == [p["originality"] for p in before["performances"]]


def test_nothing_is_cached_between_runs(ran, client):
    event, _ = ran
    send(client, event["eventCode"], name="Eva", notes=MELODY + [{"t": 400, "code": 6}])

    start(client, event)
    wait_for_run(client, event)

    eva = next(p for p in state(client, event)["performances"] if p["name"] == "Eva")
    assert eva["tribe_full"] and eva["x_full"] is not None
