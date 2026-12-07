"""The provider is a configuration choice. Swapping it never changes what the routes answer."""

import time
from types import SimpleNamespace

import pytest

from app import ai
from app.ai import FakeAdapter, GeminiVertex, Off, OpenAICompatible

from .conftest import make_settings
from .test_ai import NOTE_NAMES, ask_event, post, ran_event, route_to, tribe_ids
from .test_events import create

GEMINI = make_settings(ai_provider="gemini", gcp_project="demo-project", gemini_location="global",
                       gemini_model="gemini-test", ai_timeout_seconds=1)


class StubGenai:
    """Stands in for `google.genai.Client`: records how it was built and what it was asked."""

    built: list[dict] = []
    asked: list[dict] = []
    reply = '{"answer": "do gemini"}'
    delay = 0.0
    fail = False

    def __init__(self, **kwargs):
        StubGenai.built.append(kwargs)
        self.models = SimpleNamespace(generate_content=self._generate)

    def _generate(self, **kwargs):
        StubGenai.asked.append(kwargs)
        if StubGenai.delay:
            time.sleep(StubGenai.delay)
        if StubGenai.fail:
            raise RuntimeError("vertex unavailable")
        return SimpleNamespace(text=StubGenai.reply)


@pytest.fixture
def genai(monkeypatch):
    import google.genai

    StubGenai.built, StubGenai.asked = [], []
    StubGenai.reply, StubGenai.delay, StubGenai.fail = '{"answer": "do gemini"}', 0.0, False
    monkeypatch.setattr(google.genai, "Client", StubGenai)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    return StubGenai


# --- choosing the provider -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "provider, adapter_type",
    [("openai", OpenAICompatible), ("gemini", GeminiVertex), ("none", Off)],
)
def test_the_provider_is_chosen_by_configuration(client, provider, adapter_type):
    from app.config import configure

    configure(make_settings(ai_provider=provider))
    ai.reset()

    assert isinstance(ai.adapter(), adapter_type)


@pytest.mark.parametrize("settings", [make_settings(ai_provider="none")])
def test_with_no_provider_everything_is_rule_based_and_no_call_is_made(client, settings):
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))

    body = ask_event(client, event, "Quem foi a pessoa mais original?").json()

    assert ai.enabled() is False
    assert "original" in body["answer"].lower() and body["llmLimited"] is False


# --- Gemini on Vertex AI ------------------------------------------------------------------------------


@pytest.mark.parametrize("settings", [GEMINI])
def test_gemini_signs_in_with_the_service_account_and_never_with_a_key(client, genai, settings):
    ai.use(None)

    assert ai.complete_json("sistema", "usuario", 0.3) == {"answer": "do gemini"}

    [built] = genai.built
    assert built["vertexai"] is True
    assert built["project"] == "demo-project" and built["location"] == "global"
    assert "api_key" not in built and "credentials" not in built
    assert built["http_options"].timeout == 1000
    assert built["http_options"].retry_options.attempts == 1


@pytest.mark.parametrize("settings", [GEMINI])
def test_gemini_sends_the_system_prompt_the_user_prompt_and_asks_for_json(client, genai, settings):
    ai.complete_json("sistema", "usuario", 0.3)

    [asked] = genai.asked
    assert asked["model"] == "gemini-test" and asked["contents"] == "usuario"
    config = asked["config"]
    assert config.system_instruction == "sistema" and config.temperature == 0.3
    assert config.response_mime_type == "application/json"
    assert config.thinking_config.thinking_level == "LOW"


@pytest.mark.parametrize("settings", [GEMINI])
def test_health_names_the_gemini_model_when_gemini_answers(client, genai, settings):
    ai.use(None)

    assert client.get("/api/health").json()["model"] == "gemini-test"


@pytest.mark.parametrize("settings", [make_settings(ai_provider="none")])
def test_health_names_no_model_when_the_texts_are_rule_based(client, settings):
    ai.use(None)

    assert client.get("/api/health").json()["model"] is None


@pytest.mark.parametrize("settings", [make_settings(ai_provider="gemini")])
def test_gemini_is_off_without_a_project(client, genai, settings):
    assert ai.enabled() is False
    assert ai.complete_json("s", "u", 0.1) is None
    assert genai.built == []


@pytest.mark.parametrize("key", ["GOOGLE_API_KEY", "GEMINI_API_KEY"])
@pytest.mark.parametrize("settings", [GEMINI])
def test_an_api_key_in_the_environment_turns_gemini_off(client, genai, settings, monkeypatch, key):
    monkeypatch.setenv(key, "AIza-nao-deveria-existir")

    assert ai.enabled() is False
    assert ai.complete_json("s", "u", 0.1) is None
    assert genai.built == []


@pytest.mark.parametrize("settings", [GEMINI])
def test_the_ask_route_answers_with_the_gemini_text(client, genai, settings):
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))
    genai.reply = '{"queryId": "numbers", "params": {}, "answer": "Quatro pessoas, segundo o Gemini."}'
    before = len(genai.asked)

    body = ask_event(client, event, "quantos?").json()

    assert body["queryId"] == "numbers" and body["answer"] == "Quatro pessoas, segundo o Gemini."
    assert len(genai.asked) - before == 2  # the routing, then the wording
    assert all(call["model"] == "gemini-test" for call in genai.asked)


@pytest.mark.parametrize("settings", [GEMINI])
def test_a_gemini_error_leaves_the_rule_based_text(client, genai, settings):
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))
    genai.fail = True

    body = ask_event(client, event, "Quem foi a pessoa mais original?").json()

    assert "original" in body["answer"].lower()


@pytest.mark.parametrize("settings", [GEMINI])
def test_a_slow_gemini_is_cut_by_the_timeout(client, genai, settings):
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))
    genai.delay = 4

    started = time.monotonic()
    body = ask_event(client, event, "Quem foi a pessoa mais original?").json()

    assert time.monotonic() - started < 3.5
    assert "original" in body["answer"].lower()


@pytest.mark.parametrize("settings", [GEMINI])
def test_gemini_text_that_is_not_json_is_ignored(client, genai, settings):
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))
    genai.reply = "not json at all"

    body = ask_event(client, event, "Quem foi a pessoa mais original?").json()

    assert "original" in body["answer"].lower()


@pytest.mark.parametrize("settings", [GEMINI])
def test_the_gemini_calls_count_against_the_event_budget(client, genai, settings):
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))

    ask_event(client, event, "quantos?")

    from .test_events import cypher

    assert cypher("MATCH (e:Event {id: $e}) RETURN e.llmCalls AS n", e=event["eventCode"])[0]["n"] == len(genai.asked)


# --- the contract does not depend on the provider ------------------------------------------------------


def named(name, answer):
    adapter = FakeAdapter(answer)
    adapter.name = name
    return adapter


def keys(value):
    if isinstance(value, dict):
        return {k: keys(v) for k, v in value.items()}
    if isinstance(value, list):
        return [keys(value[0])] if value else []
    return type(value).__name__


def test_two_providers_with_the_same_words_give_the_same_responses_from_every_route(client):
    event, ids = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))
    tribe = tribe_ids(event)[0]
    composition = {"title": "Hino", "text": "Para a tribo.", "title_en": "Anthem", "text_en": "For the tribe.",
                   "notes": [{"note": NOTE_NAMES[i % 8], "t": i * 200} for i in range(8)]}

    def script(system, user):
        if "catalogo" in user:
            return {"queryId": "numbers", "params": {}}
        if "title" in system + user and "Componha" in user:
            return composition
        if "Explique" in user:
            return {"text": "Ana e Bia dançam juntas."}
        return {"answer": "Quatro pessoas."}

    seen = {}
    for provider in ("openai", "gemini"):
        ai.use(named(provider, script))
        seen[provider] = {
            "ask": ask_event(client, event, "quantos?").json(),
            # the second call reads the text the first one saved; that is the only thing that may differ
            "explain": {**post(client, event, "explain", {"a": ids["Ana"], "b": ids["Bia"]}).json(), "cached": None},
        }
    for provider in ("openai", "gemini"):
        ai.use(named(provider, script))
        seen[provider]["compose"] = post(client, event, "compose", {"tribeId": tribe}).json()
    ai.reset()

    for route in ("ask", "explain"):
        assert seen["openai"][route] == seen["gemini"][route], route
    compose_a, compose_b = seen["openai"]["compose"], seen["gemini"]["compose"]
    assert keys(compose_a) == keys(compose_b)
    assert {compose_a["title"], compose_a["text"]} == {compose_b["title"], compose_b["text"]} == {"Hino", "Para a tribo."}
    assert compose_a["generatedBy"] == compose_b["generatedBy"] == "llm"


def test_a_provider_that_fails_gives_the_same_shape_as_one_that_answers(client):
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))

    ai.use(named("gemini", route_to("numbers", answer="Quatro.")))
    answered = ask_event(client, event, "quantos?").json()

    def down(system, user):
        raise RuntimeError("down")

    ai.use(named("gemini", down))
    fallback = ask_event(client, event, "quantos?").json()
    ai.reset()

    assert keys(answered) == keys(fallback)
    assert create(client)  # the server still serves after the provider failed
