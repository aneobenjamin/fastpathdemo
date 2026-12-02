import re

import pytest
from fastapi import HTTPException
from neo4j import GraphDatabase

from app import events
from app.graph import EVENT_ID_ALPHABET, EventScope

from .conftest import TEST_PASSWORD, TEST_URI, TEST_USER

EVENT_CODE = re.compile(f"[{EVENT_ID_ALPHABET}]{{8}}")
PRESENTER_CODE = re.compile(f"([{EVENT_ID_ALPHABET}]{{4}}-){{2}}[{EVENT_ID_ALPHABET}]{{4}}")
MELODY = [{"t": 0, "code": 0}, {"t": 150, "code": 3}, {"t": 320, "code": 5}]


def create(client, title="Palestra de teste") -> dict:
    response = client.post("/api/events", json={"title": title})
    assert response.status_code == 201, response.text
    return response.json()


def presenter(code: str) -> dict:
    return {"X-Presenter-Code": code}


def cypher(query: str, **params):
    with GraphDatabase.driver(TEST_URI, auth=(TEST_USER, TEST_PASSWORD)) as driver:
        return [r.data() for r in driver.execute_query(query, params)[0]]


# --- creating an Event ----------------------------------------------------------------------------


def test_creating_an_event_returns_both_codes_once(client):
    response = client.post("/api/events", json={"title": "Palestra de teste"})
    body = response.json()

    assert response.status_code == 201
    assert EVENT_CODE.fullmatch(body["eventCode"])
    assert PRESENTER_CODE.fullmatch(body["presenterCode"])
    assert body["title"] == "Palestra de teste"
    assert response.headers["cache-control"] == "no-store"


def test_two_events_get_different_codes(client):
    first, second = create(client), create(client)

    assert first["eventCode"] != second["eventCode"]
    assert first["presenterCode"] != second["presenterCode"]


def test_the_presenter_code_is_stored_only_as_a_salted_hash(client):
    created = create(client)
    stored = cypher("MATCH (e:Event {id: $id}) RETURN properties(e) AS props", id=created["eventCode"])[0]["props"]

    assert stored["presenterHash"].startswith("scrypt$")
    assert created["presenterCode"] not in str(stored)
    assert created["presenterCode"].replace("-", "") not in str(stored)


@pytest.mark.parametrize("title", ["", "   ", "\n\t "])
def test_an_empty_title_is_refused(client, title):
    assert client.post("/api/events", json={"title": title}).status_code == 422


def test_the_title_is_cleaned(client):
    created = create(client, "  Meu\x00   evento\x07 \n com   espaços  ")

    assert created["title"] == "Meu evento com espaços"


def test_a_long_title_is_cut(client):
    assert len(create(client, "a" * 150)["title"]) == events.MAX_TITLE_LENGTH


def test_the_creation_gate_is_the_single_place_that_can_refuse(client):
    def closed() -> None:
        raise HTTPException(403, "closed")

    client.app.dependency_overrides[events.creation_gate] = closed

    assert client.post("/api/events", json={"title": "x"}).status_code == 403


# --- the public state -----------------------------------------------------------------------------


def test_anybody_with_the_event_code_reads_the_public_state(client):
    created = create(client)
    state = client.get(f"/api/events/{created['eventCode']}").json()

    assert state == {"code": created["eventCode"], "title": "Palestra de teste", "status": "open", "performances": 0}


def test_the_event_code_is_case_insensitive(client):
    created = create(client)

    assert client.get(f"/api/events/{created['eventCode'].lower()}").status_code == 200


@pytest.mark.parametrize("code", ["ZZZZZZZZ", "short", "0O1IL000", "a-b-c", "x" * 40])
def test_an_unknown_or_malformed_code_is_not_found(client, code):
    assert client.get(f"/api/events/{code}").status_code == 404


def test_the_public_state_never_carries_presenter_data(client):
    created = create(client)
    text = client.get(f"/api/events/{created['eventCode']}").text

    assert "presenter" not in text.lower()
    assert "scrypt" not in text


# --- the Presenter -------------------------------------------------------------------------------


def test_the_presenter_code_opens_the_event(client):
    created = create(client)
    response = client.post(f"/api/events/{created['eventCode']}/verify", headers=presenter(created["presenterCode"]))

    assert response.status_code == 200
    assert response.json()["code"] == created["eventCode"]
    assert response.headers["cache-control"] == "no-store"


def test_the_presenter_code_may_be_typed_loosely(client):
    created = create(client)
    loose = created["presenterCode"].replace("-", " ").lower()

    response = client.post(f"/api/events/{created['eventCode'].lower()}/verify", headers=presenter(loose))

    assert response.status_code == 200


def test_opening_the_event_counts_as_activity(client):
    created = create(client)
    before = cypher("MATCH (e:Event {id: $id}) RETURN e.lastActivityAt AS at", id=created["eventCode"])[0]["at"]

    client.post(f"/api/events/{created['eventCode']}/verify", headers=presenter(created["presenterCode"]))
    after = cypher("MATCH (e:Event {id: $id}) RETURN e.lastActivityAt AS at", id=created["eventCode"])[0]["at"]

    assert after > before


def test_a_public_read_does_not_count_as_activity(client):
    created = create(client)
    before = cypher("MATCH (e:Event {id: $id}) RETURN e.lastActivityAt AS at", id=created["eventCode"])[0]["at"]

    client.get(f"/api/events/{created['eventCode']}")
    after = cypher("MATCH (e:Event {id: $id}) RETURN e.lastActivityAt AS at", id=created["eventCode"])[0]["at"]

    assert after == before


def test_every_wrong_presenter_code_gets_the_same_refusal(client):
    mine, other = create(client), create(client)
    unknown_event = "ZZZZZZZZ"
    attempts = [
        (mine["eventCode"], None),
        (mine["eventCode"], ""),
        (mine["eventCode"], "not a code"),
        (mine["eventCode"], "AAAA-AAAA-AAAA"),
        (mine["eventCode"], other["presenterCode"]),
        (unknown_event, mine["presenterCode"]),
        ("short", mine["presenterCode"]),
    ]

    responses = []
    for code, secret in attempts:
        headers = presenter(secret) if secret is not None else {}
        responses.append(client.post(f"/api/events/{code}/verify", headers=headers))

    assert {r.status_code for r in responses} == {403}
    assert len({r.text for r in responses}) == 1


# --- isolation between Events ------------------------------------------------------------------------


def test_performances_stay_in_their_own_event(client):
    a, b = create(client, "A"), create(client, "B")
    scope_a, scope_b = EventScope(a["eventCode"]), EventScope(b["eventCode"])

    assert scope_a.add_performance("Ana", MELODY) and scope_a.add_performance("Ari", MELODY)
    assert scope_b.add_performance("Bia", MELODY)

    assert client.get(f"/api/events/{a['eventCode']}").json()["performances"] == 2
    assert client.get(f"/api/events/{b['eventCode']}").json()["performances"] == 1


def test_every_node_of_a_performance_carries_its_event(client):
    a, b = create(client, "A"), create(client, "B")
    EventScope(a["eventCode"]).add_performance("Ana", MELODY)
    EventScope(b["eventCode"]).add_performance("Bia", MELODY)

    for event in (a, b):
        rows = EventScope(event["eventCode"]).run(
            "MATCH (p:Performance {eventId: $eventId}) "
            "MATCH (e:NoteEvent {eventId: $eventId, perfId: p.id}) "
            "RETURN p.name AS name, count(e) AS notes"
        )
        assert rows == [{"name": "Ana" if event is a else "Bia", "notes": len(MELODY)}]
    assert cypher("MATCH (n) WHERE (n:Performance OR n:NoteEvent) AND n.eventId IS NULL RETURN count(n) AS c") == [{"c": 0}]


def test_one_presenter_code_does_not_open_another_event(client):
    a, b = create(client, "A"), create(client, "B")

    response = client.post(f"/api/events/{b['eventCode']}/verify", headers=presenter(a["presenterCode"]))

    assert response.status_code == 403


def test_a_performance_cannot_be_added_to_an_event_that_does_not_exist(client):
    assert EventScope("ZZZZZZZZ").add_performance("Fantasma", MELODY) is None
    assert cypher("MATCH (p:Performance) RETURN count(p) AS c") == [{"c": 0}]


def test_a_query_without_the_event_filter_is_refused(client):
    scope = EventScope(create(client)["eventCode"])

    with pytest.raises(ValueError):
        scope.run("MATCH (p:Performance) RETURN p")


def test_the_scope_will_not_take_an_event_id_from_the_caller(client):
    scope = EventScope(create(client)["eventCode"])

    with pytest.raises(ValueError):
        scope.run("MATCH (p:Performance {eventId: $eventId}) RETURN p", eventId="OTHEREVT")


@pytest.mark.parametrize("bad", ["", "abc", "ZZZZZZZ", "ZZZZZZZZZ", "zzzzzzzz", "0000OOOO", "ZZZZZZZ'", None, 12345678])
def test_the_scope_refuses_a_malformed_event_id(bad):
    with pytest.raises(ValueError):
        EventScope(bad)
