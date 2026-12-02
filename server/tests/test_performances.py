"""A Participant sends a Performance and reads their own result, over HTTP only."""

import re
import uuid

import pytest

from .test_events import MELODY, create, cypher

UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def send(client, code, name="Ana", notes=None, **extra):
    return client.post(f"/api/events/{code}/performances", json={"name": name, "notes": notes or MELODY, **extra})


def stored(code):
    return cypher("MATCH (p:Performance {eventId: $e}) RETURN p.id AS id, p.name AS name, p.noteCount AS n", e=code)


# --- sending ---------------------------------------------------------------------------------------


def test_a_performance_is_stored_in_the_event_with_a_generated_id(client):
    event = create(client)

    response = send(client, event["eventCode"])

    assert response.status_code == 201
    perf_id = response.json()["id"]
    assert UUID.fullmatch(perf_id)
    assert stored(event["eventCode"]) == [{"id": perf_id, "name": "Ana", "n": 3}]
    assert client.get(f"/api/events/{event['eventCode']}").json()["performances"] == 1


def test_the_id_comes_from_the_server_even_if_the_caller_sends_one(client):
    event = create(client)
    mine = str(uuid.uuid4())

    perf_id = send(client, event["eventCode"], id=mine, eventId="ZZZZZZZZ").json()["id"]

    assert perf_id != mine
    assert [p["id"] for p in stored(event["eventCode"])] == [perf_id]
    assert cypher("MATCH (p:Performance {eventId: 'ZZZZZZZZ'}) RETURN p") == []


def test_sending_counts_as_activity_for_the_event(client):
    event = create(client)
    before = cypher("MATCH (e:Event {id: $e}) RETURN e.lastActivityAt AS at", e=event["eventCode"])[0]["at"]

    send(client, event["eventCode"])

    after = cypher("MATCH (e:Event {id: $e}) RETURN e.lastActivityAt AS at", e=event["eventCode"])[0]["at"]
    assert after.to_native() > before.to_native()


def test_the_event_code_may_be_typed_in_lowercase(client):
    event = create(client)

    assert send(client, event["eventCode"].lower()).status_code == 201


def test_the_name_is_cleaned_before_it_is_stored(client):
    event = create(client)

    send(client, event["eventCode"], name="  Ana\u202e\x00   Maria\n")

    assert stored(event["eventCode"])[0]["name"] == "Ana Maria"


def test_a_long_name_is_cut(client):
    event = create(client)

    send(client, event["eventCode"], name="x" * 100)

    assert stored(event["eventCode"])[0]["name"] == "x" * 24


def test_text_that_looks_like_code_is_kept_as_plain_data(client):
    event = create(client)
    name = "<img src=x onerror=alert(1)>'; MATCH (n) DETACH DELETE n //"

    assert send(client, event["eventCode"], name=name).status_code == 201

    assert stored(event["eventCode"])[0]["name"] == name[:24]
    assert cypher("MATCH (e:Event) RETURN count(e) AS n")[0]["n"] == 1


def test_an_event_that_does_not_exist_is_refused(client):
    assert send(client, "ABCDEFGH").status_code == 404
    assert send(client, "not-a-code").status_code == 404


def test_a_closed_event_is_refused(client):
    event = create(client)
    cypher("MATCH (e:Event {id: $e}) SET e.status = 'closed'", e=event["eventCode"])

    response = send(client, event["eventCode"])

    assert response.status_code == 409
    assert response.json()["detail"] == "i18n:event_closed"
    assert stored(event["eventCode"]) == []


NOTE = {"t": 100, "code": 1}


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "Ana", "notes": MELODY[:2]},
        {"name": "Ana", "notes": [{"t": i, "code": 1} for i in range(401)]},
        {"name": "Ana", "notes": MELODY + [{"t": 400, "code": 8}]},
        {"name": "Ana", "notes": MELODY + [{"t": 400, "code": -1}]},
        {"name": "Ana", "notes": MELODY + [{"t": 400, "code": 1.5}]},
        {"name": "Ana", "notes": [{"t": -1, "code": 1}] + MELODY},
        {"name": "Ana", "notes": MELODY + [{"t": 20000, "code": 1}]},
        {"name": "Ana", "notes": MELODY + [{"t": 5000, "code": 1}, {"t": 4000, "code": 1}]},
        {"name": "Ana", "notes": MELODY + [{"t": "soon", "code": 1}]},
        {"name": "A", "notes": MELODY},
        {"name": "\u202e\x00 ", "notes": MELODY},
        {"name": "x" * 201, "notes": MELODY},
        {"notes": MELODY},
        {"name": "Ana"},
        {"name": 7, "notes": MELODY},
        {"name": "Ana", "notes": "ABC"},
    ],
)
def test_an_invalid_performance_is_refused_and_stores_nothing(client, payload):
    event = create(client)

    response = client.post(f"/api/events/{event['eventCode']}/performances", json=payload)

    assert response.status_code == 422
    assert stored(event["eventCode"]) == []


def test_not_a_number_is_refused(client):
    event = create(client)

    response = client.post(
        f"/api/events/{event['eventCode']}/performances",
        content='{"name": "Ana", "notes": [{"t": NaN, "code": 1}, {"t": 1, "code": 1}, {"t": 2, "code": 1}]}',
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 422
    assert stored(event["eventCode"]) == []


# --- reading one's own result --------------------------------------------------------------------


def test_the_participant_reads_their_own_result(client):
    event = create(client)
    perf_id = send(client, event["eventCode"]).json()["id"]
    cypher(
        "MATCH (p:Performance {id: $id}) SET p.profileTitle = 'Maestra', p.profileText = 'Toca com calma', p.originality = 0.7",
        id=perf_id,
    )

    response = client.get(f"/api/events/{event['eventCode']}/performances/{perf_id}/result")

    assert response.status_code == 200
    body = response.json()
    assert body["profileTitle"] == "Maestra"
    assert body["originality"] == 0.7
    assert body["tribeName"] is None


def test_before_the_run_the_result_is_empty_but_it_exists(client):
    event = create(client)
    perf_id = send(client, event["eventCode"]).json()["id"]

    response = client.get(f"/api/events/{event['eventCode']}/performances/{perf_id}/result")

    assert response.status_code == 200
    assert response.json()["profileTitle"] is None


def test_a_result_is_not_readable_through_another_event(client):
    first, second = create(client), create(client)
    perf_id = send(client, first["eventCode"]).json()["id"]

    assert client.get(f"/api/events/{second['eventCode']}/performances/{perf_id}/result").status_code == 404
    assert client.get(f"/api/events/{first['eventCode']}/performances/{perf_id}/result").status_code == 200


@pytest.mark.parametrize("perf_id", ["nope", "x" * 100, "00000000-0000-0000-0000-000000000000"])
def test_an_unknown_performance_is_not_found(client, perf_id):
    event = create(client)

    assert client.get(f"/api/events/{event['eventCode']}/performances/{perf_id}/result").status_code == 404
