import pytest
from fastapi import APIRouter, FastAPI

from app.policy import POLICIES, PolicyRouter, RouteWithoutPolicy, include, route_policies

# The old global routes: open to anybody and not tied to an Event. This list only shrinks: each route
# leaves it (and gets a real policy) in the ticket that makes it Event-aware. Adding a route here is a
# decision to review, not a default.
LEGACY_ROUTES = {
    ("GET", "/api/health"),
    ("POST", "/api/explain"),
    ("POST", "/api/compose"),
    ("POST", "/api/ask"),
    ("GET", "/api/ask/suggestions"),
}


def test_every_api_route_declares_a_policy(client):
    policies = route_policies(client.app)
    api = {key: policy for key, policy in policies.items() if key[1].startswith("/api")}

    assert api, "no API routes found"
    assert {key for key, policy in api.items() if policy not in POLICIES} == set()


def test_the_legacy_routes_are_exactly_the_known_list(client):
    legacy = {key for key, policy in route_policies(client.app).items() if policy == "legacy"}

    assert legacy == LEGACY_ROUTES


def test_the_event_routes_have_the_right_policy(client):
    policies = route_policies(client.app)

    assert policies[("POST", "/api/events")] == "public"
    assert policies[("GET", "/api/events/{code}")] == "public"
    assert policies[("POST", "/api/events/{code}/verify")] == "presenter"
    assert policies[("POST", "/api/events/{code}/performances")] == "public"
    assert policies[("GET", "/api/events/{code}/performances/{performance_id}/result")] == "public"


def test_what_deletes_or_seeds_data_is_never_public_or_legacy(client):
    policies = route_policies(client.app)

    for method, path in [("GET", "/api/events/{code}/lobby"), ("GET", "/api/events/{code}/state"),
                         ("POST", "/api/events/{code}/seed"), ("POST", "/api/events/{code}/reset"),
                         ("POST", "/api/events/{code}/run"), ("GET", "/api/events/{code}/job"),
                         ("GET", "/api/events/{code}/session"), ("POST", "/api/events/{code}/session/warmup"),
                         ("DELETE", "/api/events/{code}/session"),
                         ("POST", "/api/events/{code}/close"), ("POST", "/api/events/{code}/reopen")]:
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
