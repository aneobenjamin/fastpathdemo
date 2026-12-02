import pytest
from fastapi import APIRouter, FastAPI

from app.policy import POLICIES, PolicyRouter, RouteWithoutPolicy, include, route_policies

# The server has no global data route left: the only one not tied to an Event is the health check.
GLOBAL_ROUTES = {("GET", "/api/health")}


def test_every_api_route_declares_a_policy(client):
    policies = route_policies(client.app)
    api = {key: policy for key, policy in policies.items() if key[1].startswith("/api")}

    assert api, "no API routes found"
    assert {key for key, policy in api.items() if policy not in POLICIES} == set()


def test_the_only_route_outside_an_event_is_the_health_check(client):
    outside = {key for key in route_policies(client.app) if key[1].startswith("/api") and "{code}" not in key[1]}

    assert outside == GLOBAL_ROUTES | {("POST", "/api/events")}
    assert route_policies(client.app)[("GET", "/api/health")] == "public"


def test_there_is_no_legacy_policy_any_more():
    assert "legacy" not in POLICIES


def test_the_event_routes_have_the_right_policy(client):
    policies = route_policies(client.app)

    assert policies[("POST", "/api/events")] == "public"
    assert policies[("GET", "/api/events/{code}")] == "public"
    assert policies[("POST", "/api/events/{code}/verify")] == "presenter"
    assert policies[("POST", "/api/events/{code}/performances")] == "public"
    assert policies[("GET", "/api/events/{code}/performances/{performance_id}/result")] == "public"


def test_what_deletes_or_seeds_data_is_never_public(client):
    policies = route_policies(client.app)

    for method, path in [("GET", "/api/events/{code}/lobby"), ("GET", "/api/events/{code}/state"),
                         ("POST", "/api/events/{code}/seed"), ("POST", "/api/events/{code}/reset"),
                         ("POST", "/api/events/{code}/run"), ("GET", "/api/events/{code}/job"),
                         ("GET", "/api/events/{code}/session"), ("POST", "/api/events/{code}/session/warmup"),
                         ("DELETE", "/api/events/{code}/session"),
                         ("POST", "/api/events/{code}/close"), ("POST", "/api/events/{code}/reopen"),
                         ("POST", "/api/events/{code}/ask"), ("GET", "/api/events/{code}/ask/suggestions"),
                         ("POST", "/api/events/{code}/explain"), ("POST", "/api/events/{code}/compose")]:
        assert policies[(method, path)] == "presenter"
    assert ("POST", "/api/seed") not in policies and ("POST", "/api/reset") not in policies


def test_a_route_without_a_policy_does_not_register():
    router = PolicyRouter()

    with pytest.raises(RouteWithoutPolicy):
        router.get("/api/oops")(lambda: {})

    assert router.routes == []


def test_an_unknown_policy_does_not_register():
    with pytest.raises(RouteWithoutPolicy):
        PolicyRouter().post("/api/oops", policy="everybody")(lambda: {})


def test_a_presenter_route_must_carry_the_event_code():
    with pytest.raises(RouteWithoutPolicy):
        PolicyRouter().post("/api/run", policy="presenter")(lambda: {})


def test_a_presenter_route_refuses_a_caller_without_the_code(client):
    router = PolicyRouter()

    @router.post("/api/events/{code}/secret", policy="presenter")
    def secret(code: str) -> dict:
        return {"ok": True}

    include(client.app, router)

    assert client.post("/api/events/ZZZZZZZZ/secret").status_code == 403


def test_a_plain_router_cannot_be_included():
    with pytest.raises(RouteWithoutPolicy):
        include(FastAPI(), APIRouter())


def test_a_route_cannot_hide_from_the_policy_audit():
    with pytest.raises(RouteWithoutPolicy):
        PolicyRouter().get("/api/hidden", policy="public", include_in_schema=False)(lambda: {})
