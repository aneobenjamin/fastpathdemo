"""The Presenter controls an Event: Stage state, Echoes, reset. Everything else is refused."""

import pytest

from app.policy import route_policies

from .test_events import MELODY, create, cypher, presenter
from .test_performances import send


def lobby(client, event):
    return client.get(f"/api/events/{event['eventCode']}/lobby", headers=presenter(event["presenterCode"]))


def state(client, event):
    return client.get(f"/api/events/{event['eventCode']}/state", headers=presenter(event["presenterCode"])).json()


def seed(client, event, per=1):
    return client.post(
        f"/api/events/{event['eventCode']}/seed", json={"perArchetype": per}, headers=presenter(event["presenterCode"])
    )


def reset(client, event, keep_bots=True):
    return client.post(
        f"/api/events/{event['eventCode']}/reset", json={"keepBots": keep_bots}, headers=presenter(event["presenterCode"])
    )


# --- who may call -----------------------------------------------------------------------------------


def test_every_presenter_route_refuses_a_caller_without_the_code_or_with_another_events_code(client):
    mine, other = create(client), create(client)
    routes = [key for key, policy in route_policies(client.app).items() if policy == "presenter"]
    assert len(routes) >= 5

    for method, path in routes:
        url = path.replace("{code}", mine["eventCode"])
        body = {"json": {}} if method == "POST" else {}
        assert client.request(method, url, **body).status_code == 403, (method, path)
        wrong = client.request(method, url, headers=presenter(other["presenterCode"]), **body)
        assert wrong.status_code == 403, (method, path)


def test_the_event_code_alone_does_not_give_access_to_the_stage_data(client):
    event = create(client)
    send(client, event["eventCode"])

    for suffix in ("lobby", "state"):
        assert client.get(f"/api/events/{event['eventCode']}/{suffix}").status_code == 403


def test_a_participant_cannot_seed_or_reset(client):
    event = create(client)
    send(client, event["eventCode"])

    assert client.post(f"/api/events/{event['eventCode']}/seed", json={"perArchetype": 1}).status_code == 403
    assert client.post(f"/api/events/{event['eventCode']}/reset", json={"keepBots": False}).status_code == 403
    assert cypher("MATCH (p:Performance) RETURN count(p) AS n")[0]["n"] == 1


def test_the_old_global_routes_are_gone(client):
    for method, path in [("get", "/api/lobby"), ("get", "/api/state"), ("post", "/api/seed"), ("post", "/api/reset"),
                         ("post", "/api/ask"), ("get", "/api/ask/suggestions"), ("post", "/api/explain"),
                         ("post", "/api/compose")]:
        assert getattr(client, method)(path).status_code in (404, 405), path


# --- what the Stage reads -----------------------------------------------------------------------------


def test_the_lobby_counts_people_echoes_and_notes_of_the_event(client):
    event = create(client)
    send(client, event["eventCode"], name="Ana")
    seeded = seed(client, event).json()

    body = lobby(client, event).json()

    assert body["count"] == 1
    assert [p["name"] for p in body["recent"]] == ["Ana"]
    assert body["bots"] == seeded["bots"] > 0
    assert body["totalNotes"] >= len(MELODY)


def test_the_state_carries_the_performances_with_their_notes(client):
    event = create(client)
    send(client, event["eventCode"], name="Ana")

    body = state(client, event)

    assert body["hasResults"] is False
    assert body["tribes"] == [] and body["similar"] == []
    assert body["job"]["status"] == "idle"
    [ana] = body["performances"]
    assert ana["name"] == "Ana"
    assert [n["code"] for n in ana["notes"]] == [n["code"] for n in MELODY]
    assert ana["facts"]
    assert "nodeId" not in ana


def test_the_state_of_an_event_never_shows_another_event(client):
    first, second = create(client), create(client)
    send(client, first["eventCode"], name="Ana")
    seed(client, first)
    send(client, second["eventCode"], name="Bia")

    assert [p["name"] for p in state(client, second)["performances"]] == ["Bia"]
    assert lobby(client, second).json()["bots"] == 0


# --- Echoes and reset ---------------------------------------------------------------------------------


def test_each_event_has_its_own_echoes(client):
    first, second = create(client), create(client)

    seeded = seed(client, first, per=2).json()

    assert lobby(client, first).json()["bots"] == seeded["bots"] == 12
    assert lobby(client, second).json()["bots"] == 0
    assert cypher("MATCH (p:Performance {isBot: true}) RETURN DISTINCT p.eventId AS e") == [{"e": first["eventCode"]}]


def test_seeding_again_replaces_the_echoes_instead_of_piling_up(client):
    event = create(client)
    seed(client, event, per=2)

    seed(client, event, per=1)

    assert lobby(client, event).json()["bots"] == 6


def test_seeding_does_not_count_toward_the_people_of_the_event(client):
    event = create(client)
    seed(client, event)

    assert client.get(f"/api/events/{event['eventCode']}").json()["performances"] == 0


@pytest.mark.parametrize("per", [0, -1, 13, "many"])
def test_a_silly_number_of_echoes_is_refused(client, per):
    event = create(client)

    response = client.post(
        f"/api/events/{event['eventCode']}/seed", json={"perArchetype": per}, headers=presenter(event["presenterCode"])
    )

    assert response.status_code == 422
    assert lobby(client, event).json()["bots"] == 0


def test_reset_can_keep_the_echoes_and_drop_the_people(client):
    event = create(client)
    send(client, event["eventCode"])
    seed(client, event)

    removed = reset(client, event, keep_bots=True).json()

    assert removed == {"removed": 1}
    body = lobby(client, event).json()
    assert body["count"] == 0 and body["bots"] == 6


def test_reset_everything_removes_the_echoes_too_and_their_notes(client):
    event = create(client)
    send(client, event["eventCode"])
    seed(client, event)

    reset(client, event, keep_bots=False)

    assert lobby(client, event).json() == {"count": 0, "recent": [], "bots": 0, "totalNotes": 0}


def test_reset_clears_the_results_of_the_event(client):
    event = create(client)
    perf_id = send(client, event["eventCode"]).json()["id"]
    cypher(
        """
        MATCH (p:Performance {id: $id}) SET p.profileTitle = 'Maestra', p.originality = 0.4, p.tribe_full = 'full-0'
        CREATE (t:Tribe {id: 'full-0', eventId: $e, mode: 'full', index: 0})
        CREATE (p)-[:IN_TRIBE {mode: 'full'}]->(t)
        """,
        id=perf_id,
        e=event["eventCode"],
    )
    assert state(client, event)["hasResults"] is True

    reset(client, event, keep_bots=True)  # drops the person too; what matters here is that no result survives

    assert state(client, event)["hasResults"] is False
    assert cypher("MATCH (t:Tribe) RETURN count(t) AS n")[0]["n"] == 0


def test_reset_of_one_event_leaves_another_untouched(client):
    first, second = create(client), create(client)
    send(client, first["eventCode"])
    send(client, second["eventCode"])
    seed(client, second)
    cypher("CREATE (:Tribe {id: 'full-0', eventId: $e, mode: 'full', index: 0})", e=second["eventCode"])

    reset(client, first, keep_bots=False)

    assert lobby(client, first).json()["count"] == 0
    assert lobby(client, second).json()["count"] == 1
    assert lobby(client, second).json()["bots"] == 6
    assert state(client, second)["hasResults"] is True


def test_seeding_and_resetting_count_as_activity(client):
    event = create(client)
    before = cypher("MATCH (e:Event {id: $e}) RETURN e.lastActivityAt AS at", e=event["eventCode"])[0]["at"]

    seed(client, event)

    after = cypher("MATCH (e:Event {id: $e}) RETURN e.lastActivityAt AS at", e=event["eventCode"])[0]["at"]
    assert after.to_native() > before.to_native()


def test_reset_keeps_the_echoes_but_forgets_what_the_run_wrote_on_them(client):
    event = create(client)
    seed(client, event)
    cypher("MATCH (p:Performance {eventId: $e}) SET p.tribe_full = 'full-0', p.x_full = 0.3, p.emb_full = [0.1]", e=event["eventCode"])

    reset(client, event, keep_bots=True)

    echoes = state(client, event)["performances"]
    assert len(echoes) == 6
    assert all(p["tribe_full"] is None and p["x_full"] is None and p["emb_full"] is None for p in echoes)
