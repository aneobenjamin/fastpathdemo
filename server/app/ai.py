"""The one switch point for the language model: pick a provider here, nothing else in the code knows which.

An adapter only knows how to turn a system prompt and a user prompt into a JSON object. Everything around that is
shared and lives here: the short timeout (an adapter that hangs never holds up the Stage), and turning any failure
into `None`, which makes the caller use its rule-based fallback text.

Adapters:
- `OpenAICompatible`: OpenAI and anything that speaks its API (OPENAI_BASE_URL).
- `FakeAdapter`: for tests; it records every prompt it was given and answers with whatever the test says.
The Gemini adapter (Vertex AI) is added next to these.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Protocol

from .config import settings

log = logging.getLogger(__name__)


class Adapter(Protocol):
    name: str

    def available(self) -> bool: ...

    def complete_json(self, system: str, user: str, temperature: float, timeout: float) -> dict:
        """Returns the parsed JSON object. Raises on any failure."""
        ...


class OpenAICompatible:
    name = "openai"

    def __init__(self) -> None:
        self._client = None

    def available(self) -> bool:
        return bool(settings.openai_api_key)

    def complete_json(self, system: str, user: str, temperature: float, timeout: float) -> dict:
        if self._client is None:
            from openai import OpenAI

            # The key lives in this client only; it is never part of a prompt.
            self._client = OpenAI(
                api_key=settings.openai_api_key, base_url=settings.openai_base_url, timeout=timeout, max_retries=0
            )
        response = self._client.chat.completions.create(
            model=settings.openai_model,
            temperature=temperature,
            response_format={"type": "json_object"},
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        )
        return json.loads(response.choices[0].message.content or "{}")


class FakeAdapter:
    """A stand-in for tests. `answer(system, user)` returns the dict to reply with, or raises to simulate a failure."""

    name = "fake"

    def __init__(self, answer: Callable[[str, str], dict] | None = None) -> None:
        self.answer = answer or (lambda system, user: {})
        self.calls: list[tuple[str, str]] = []

    def available(self) -> bool:
        return True

    def complete_json(self, system: str, user: str, temperature: float, timeout: float) -> dict:
        self.calls.append((system, user))
        return self.answer(system, user)


_PROVIDERS: dict[str, Callable[[], Adapter]] = {"openai": OpenAICompatible}
_adapter: Adapter | None = None
_pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="ai")


def use(adapter: Adapter | None) -> None:
    """Pins an adapter (tests). `None` goes back to the configured provider."""
    global _adapter
    _adapter = adapter


def reset() -> None:
    use(None)


def adapter() -> Adapter:
    global _adapter
    if _adapter is None:
        provider = settings.ai_provider
        if provider not in _PROVIDERS:
            raise ValueError(f"unknown AI_PROVIDER {provider!r}; choose one of {sorted(_PROVIDERS)}")
        _adapter = _PROVIDERS[provider]()
    return _adapter


def enabled() -> bool:
    try:
        return adapter().available()
    except ValueError:
        log.error("AI_PROVIDER is not a known provider; the rule-based texts are used")
        return False


def complete_json(system: str, user: str, temperature: float) -> dict | None:
    """One call, with a short timeout. None on any failure (timeout, provider error, bad JSON): use the fallback text."""
    timeout = float(settings.ai_timeout_seconds)
    try:
        chosen = adapter()
        future = _pool.submit(chosen.complete_json, system, user, temperature, timeout)
        result = future.result(timeout=timeout)
    except FutureTimeout:
        log.warning("AI call timed out after %.0fs; using the fallback text", timeout)
        return None
    except Exception as exc:  # the Stage must keep working without the model
        log.warning("AI call failed (%s); using the fallback text", type(exc).__name__)
        return None
    return result if isinstance(result, dict) else None
