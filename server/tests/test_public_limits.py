"""The public routes are bounded: Event size, requests per address, and who may call from a browser."""

import pytest

from app import ratelimit

from .conftest import DEV_ORIGIN, make_settings
from .test_events import create
from .test_performances import send


@pytest.fixture
def settings():
    return make_settings(max_performances_per_event=2, rate_limit_writes_per_min=4, rate_limit_reads_per_min=3)


def test_an_event_that_is_full_refuses_more_performances(client):
    event = create(client)
    assert send(client, event["eventCode"]).status_code == 201
    assert send(client, event["eventCode"]).status_code == 201

    response = send(client, event["eventCode"])

    assert response.status_code == 409
    assert response.json()["detail"] == "i18n:event_full"
    assert client.get(f"/api/events/{event['eventCode']}").json()["performances"] == 2


def test_the_size_limit_is_per_event(client):
    first, second = create(client), create(client)
    ratelimit.reset()  # creating an Event is a write too; this test is about Event size, not about the address
    send(client, first["eventCode"])
    send(client, first["eventCode"])

    assert send(client, second["eventCode"]).status_code == 201


def test_too_many_sends_from_one_address_are_slowed_down(client):
    event = create(client)
    for _ in range(4):
        send(client, "ABCDEFGH")  # refused for another reason, but it still counts

    response = send(client, event["eventCode"])

    assert response.status_code == 429
    assert response.json()["detail"] == "i18n:rate_limited"
    assert int(response.headers["retry-after"]) >= 1


def test_reading_has_its_own_limit(client):
    event = create(client)
    url = f"/api/events/{event['eventCode']}/performances/nope/result"
    for _ in range(3):
        assert client.get(url).status_code == 404

    assert client.get(url).status_code == 429
    assert send(client, event["eventCode"]).status_code == 201


def test_the_limit_forgets_after_a_minute(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(ratelimit, "clock", lambda: now[0])
    ratelimit.reset()
    assert [ratelimit.allow("a", 2) for _ in range(2)] == [None, None]
    assert ratelimit.allow("a", 2) is not None
    assert ratelimit.allow("b", 2) is None

    now[0] += 61

    assert ratelimit.allow("a", 2) is None
    ratelimit.reset()


def test_the_dev_server_origin_may_call_the_api_from_a_browser(client):
    preflight = client.options(
        "/api/events",
        headers={"Origin": DEV_ORIGIN, "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"},
    )

    assert preflight.headers["access-control-allow-origin"] == DEV_ORIGIN


@pytest.mark.parametrize("origin", ["https://evil.example", "http://localhost:5173.evil.example", "https://aneobenjamin.github.io", "null"])
def test_any_other_origin_gets_no_cors_permission(client, origin):
    preflight = client.options("/api/events", headers={"Origin": origin, "Access-Control-Request-Method": "POST"})
    simple = client.get("/api/events/ABCDEFGH", headers={"Origin": origin})

    assert "access-control-allow-origin" not in preflight.headers
    assert "access-control-allow-origin" not in simple.headers


def test_a_flood_of_wrong_presenter_codes_is_cut_before_it_costs_cpu(client):
    event = create(client)
    url = f"/api/events/{event['eventCode']}/state"
    for _ in range(3):
        assert client.get(url, headers={"X-Presenter-Code": "AAAA-AAAA-AAAA"}).status_code == 403

    assert client.get(url, headers={"X-Presenter-Code": "AAAA-AAAA-AAAA"}).status_code == 429
    assert client.get(url, headers={"X-Presenter-Code": event["presenterCode"]}).status_code == 429


def read_from(client, event, forwarded):
    url = f"/api/events/{event['eventCode']}/performances/nope/result"
    return client.get(url, headers={"X-Forwarded-For": forwarded}).status_code


CLOUD_RUN = make_settings(trust_forwarded_for=True, rate_limit_writes_per_min=4, rate_limit_reads_per_min=3)


@pytest.mark.parametrize("settings", [CLOUD_RUN])
def test_behind_cloud_run_each_caller_has_its_own_limit(client):
    event = create(client)
    for _ in range(3):
        assert read_from(client, event, "203.0.113.1") == 404

    assert read_from(client, event, "203.0.113.1") == 429
    assert read_from(client, event, "203.0.113.2") == 404


@pytest.mark.parametrize("settings", [CLOUD_RUN])
def test_entries_the_caller_writes_before_the_one_cloud_run_appends_do_not_open_a_new_limit(client):
    event = create(client)
    statuses = [read_from(client, event, f"198.51.100.{i}, 203.0.113.1") for i in range(4)]

    assert statuses == [404, 404, 404, 429]


def test_without_cloud_run_the_header_is_ignored(client):
    event = create(client)
    statuses = [read_from(client, event, f"203.0.113.{i}") for i in range(4)]

    assert statuses == [404, 404, 404, 429]
