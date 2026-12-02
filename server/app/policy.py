"""Every route declares who may call it. A route without a policy does not register.

- `public`:    anybody (Participants hold only the Event code).
- `presenter`: needs the Event code in the path (`{code}`) and the Presenter code in the `X-Presenter-Code` header.
- `legacy`:    the old global routes, still open. They leave as each one becomes Event-aware; a test pins the list.
"""

from __future__ import annotations

from typing import Any, Callable, Literal

from fastapi import APIRouter, Depends, Header, HTTPException

from . import events
from .ratelimit import limit_reads

Policy = Literal["public", "presenter", "legacy"]
POLICIES: tuple[str, ...] = ("public", "presenter", "legacy")
PRESENTER_HEADER = "X-Presenter-Code"


class RouteWithoutPolicy(Exception):
    """Raised at registration: the app must not start with a route nobody classified."""


def require_presenter(code: str, x_presenter_code: str | None = Header(default=None, alias=PRESENTER_HEADER)) -> str:
    if not events.verify_presenter(code, x_presenter_code):
        # Same answer for an unknown Event and a wrong code: the response does not say which Events exist.
        raise HTTPException(403, "i18n:presenter_code_invalid")
    return events.normalize_event_code(code) or ""


class PolicyRouter(APIRouter):
    """An APIRouter whose route decorators require `policy=`."""

    def _classify(self, path: str, policy: str | None, kwargs: dict[str, Any]) -> dict[str, Any]:
        if policy not in POLICIES:
            raise RouteWithoutPolicy(f"{path}: declare policy= one of {POLICIES}")
        if policy == "presenter":
            if "{code}" not in self.prefix + path:
                raise RouteWithoutPolicy(f"{self.prefix}{path}: a presenter route needs the Event code as {{code}} in its path")
            # Checking the code is slow on purpose (scrypt), so a flood of guesses must be cut before it costs CPU.
            kwargs["dependencies"] = [Depends(limit_reads), Depends(require_presenter), *kwargs.get("dependencies", [])]
        if kwargs.get("include_in_schema") is False:
            raise RouteWithoutPolicy(f"{path}: a route may not hide from the schema (the policy audit reads it)")
        extra = dict(kwargs.get("openapi_extra") or {})
        extra["x-policy"] = policy
        kwargs["openapi_extra"] = extra
        return kwargs

    def _verb(self, parent: Callable[..., Any], path: str, policy: str | None, kwargs: dict[str, Any]):
        return parent(path, **self._classify(path, policy, kwargs))

    def get(self, path: str, *, policy: str | None = None, **kwargs: Any):  # type: ignore[override]
        return self._verb(super().get, path, policy, kwargs)

    def post(self, path: str, *, policy: str | None = None, **kwargs: Any):  # type: ignore[override]
        return self._verb(super().post, path, policy, kwargs)

    def put(self, path: str, *, policy: str | None = None, **kwargs: Any):  # type: ignore[override]
        return self._verb(super().put, path, policy, kwargs)

    def delete(self, path: str, *, policy: str | None = None, **kwargs: Any):  # type: ignore[override]
        return self._verb(super().delete, path, policy, kwargs)

    def patch(self, path: str, *, policy: str | None = None, **kwargs: Any):  # type: ignore[override]
        return self._verb(super().patch, path, policy, kwargs)


def include(app, router: APIRouter) -> None:
    """Adds a router to the app. Only a PolicyRouter is accepted, so no route skips the policy."""
    if not isinstance(router, PolicyRouter):
        raise RouteWithoutPolicy("only a PolicyRouter can be included in the app")
    app.include_router(router)


def route_policies(app) -> dict[tuple[str, str], str]:
    """{(METHOD, path): policy} for every route in the app's OpenAPI document, for tests and diagnostics."""
    found: dict[tuple[str, str], str] = {}
    for path, operations in app.openapi().get("paths", {}).items():
        for method, operation in operations.items():
            found[(method.upper(), path)] = operation.get("x-policy", "none")
    return found
