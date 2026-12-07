"""The one switch point for the language model: pick a provider here, nothing else in the code knows which.

An adapter only knows how to turn a system prompt and a user prompt into a JSON object. Everything around that is
shared and lives here: the short timeout (an adapter that hangs never holds up the Stage), and turning any failure
into `None`, which makes the caller use its rule-based fallback text.

Adapters:
- `OpenAICompatible`: OpenAI and anything that speaks its API (OPENAI_BASE_URL).
- `FakeAdapter`: for tests; it records every prompt it was given and answers with whatever the test says.
- `GeminiVertex`: Gemini on Vertex AI, signed in by the service account the server runs as (Application Default
  Credentials). It takes no API key, and none is ever passed to it.
- `Off`: no model at all; every text is the rule-based one.
`AI_PROVIDER` picks one of `openai`, `gemini`, `none`.
"""

from __future__ import annotations

import json
import logging
import os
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


FORBIDDEN_KEYS = ("GOOGLE_API_KEY", "GEMINI_API_KEY")


class GeminiVertex:
    """Gemini through Vertex AI. Identity comes from the environment (the Cloud Run service account, or `gcloud auth
    application-default login` on a laptop); there is no key to configure, so there is none to leak."""

    name = "gemini"

    def __init__(self) -> None:
        self._client = None

    def available(self) -> bool:
        if not settings.gcp_project:
            return False
        present = [name for name in FORBIDDEN_KEYS if os.environ.get(name)]
        if present:
            # The rule is "no API key anywhere". Better no Gemini than a key quietly doing the signing in.
            log.error("%s is set; Gemini on Vertex AI uses the service account only, so it stays off", ", ".join(present))
            return False
        return True

    def _client_for(self, timeout: float):
        if self._client is None:
            from google import genai
            from google.genai import types

            self._client = genai.Client(
                vertexai=True,
                project=settings.gcp_project,
                location=settings.gemini_location,
                http_options=types.HttpOptions(
                    timeout=int(timeout * 1000), retry_options=types.HttpRetryOptions(attempts=1)
                ),
            )
        return self._client

    def complete_json(self, system: str, user: str, temperature: float, timeout: float) -> dict:
        from google.genai import types

        response = self._client_for(timeout).models.generate_content(
            model=settings.gemini_model,
            contents=user,
            config=types.GenerateContentConfig(
                system_instruction=system,
                temperature=temperature,
                response_mime_type="application/json",
                thinking_config=types.ThinkingConfig(thinking_level=settings.gemini_thinking_level),
            ),
        )
        return json.loads(response.text or "{}")


class Off:
    """The "none" provider: the Stage works with the rule-based texts only."""

    name = "none"

    def available(self) -> bool:
        return False

    def complete_json(self, system: str, user: str, temperature: float, timeout: float) -> dict:
        raise RuntimeError("no model configured")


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


_PROVIDERS: dict[str, Callable[[], Adapter]] = {"openai": OpenAICompatible, "gemini": GeminiVertex, "none": Off}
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


def model_name() -> str | None:
    """The model behind the configured provider, or None when the texts are rule-based."""
    if not enabled():
        return None
    return {"gemini": settings.gemini_model, "openai": settings.openai_model}.get(adapter().name)


def complete_json(system: str, user: str, temperature: float) -> dict | None:
    """One call, with a short timeout. None on any failure (timeout, provider error, bad JSON): use the fallback text."""
    if not enabled():
        return None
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
