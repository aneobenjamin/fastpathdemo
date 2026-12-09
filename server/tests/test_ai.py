"""The AI layer belongs to one Event: ask, explain and compose answer from that Event only, for its Presenter only."""

import json
import re
import time

import numpy as np
import pytest

from app import ai, analytics, ask, bots, fastpath_local, llm, pipeline
from app.ai import FakeAdapter
from app.config import settings
from app.graph import EventScope
from app.notes import NOTES

from .conftest import make_settings
from .test_events import create, cypher, presenter
from .test_presenter import seed
from .test_runs import people, start, wait_for_run

NOTE_NAMES = [n["name"] for n in NOTES]


@pytest.fixture
def model(client):
    """A fake language model pinned as the adapter. Set `model.answer` to script it."""
    fake = FakeAdapter()
    ai.use(fake)
    yield fake
    ai.reset()


def route_to(query_id, *, answer="resposta do modelo", **params):
    """A scripted model: it picks `query_id` for the question and words the answer with `answer`."""

    def reply(system, user):
        if "catalogo" in user:
            return {"queryId": query_id, "params": params}
        return {"answer": answer}

    return reply


def ran_event(client, names, title="Evento"):
    """An Event after one run. The run itself is rule-based here, so it neither uses a scripted model nor spends calls."""
    pinned = ai._adapter
    ai.use(None)
    try:
        event = create(client, title)
        ids = people(client, event, names)
        seed(client, event)
        assert start(client, event).status_code == 200
        assert wait_for_run(client, event)["status"] == "done"
    finally:
        ai.use(pinned)
    return event, ids


def post(client, event, suffix, body):
    return client.post(f"/api/events/{event['eventCode']}/{suffix}", json=body, headers=presenter(event["presenterCode"]))


def ask_event(client, event, question="Quem foi a mais original?", lang="pt"):
    return post(client, event, "ask", {"question": question, "lang": lang})


def tribe_ids(event):
    return [r["id"] for r in cypher("MATCH (t:Tribe {eventId: $e, mode: 'full'}) RETURN t.id AS id", e=event["eventCode"])]


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from strings(v)


# --- who may ask ----------------------------------------------------------------------------------------


def test_asking_needs_the_presenter_code_of_that_event(client):
    mine, other = create(client), create(client)
    body = {"question": "Quantas pessoas?"}

    assert client.post(f"/api/events/{mine['eventCode']}/ask", json=body).status_code == 403
    wrong = client.post(f"/api/events/{mine['eventCode']}/ask", json=body, headers=presenter(other["presenterCode"]))
    assert wrong.status_code == 403
    assert client.get(f"/api/events/{mine['eventCode']}/ask/suggestions").status_code == 403


def test_the_suggestions_come_in_both_languages(client):
    event = create(client)
    headers = presenter(event["presenterCode"])

    pt = client.get(f"/api/events/{event['eventCode']}/ask/suggestions", headers=headers).json()
    en = client.get(f"/api/events/{event['eventCode']}/ask/suggestions?lang=en", headers=headers).json()

    assert pt == ask.SUGGESTIONS["pt"] and en == ask.SUGGESTIONS["en"]


@pytest.mark.parametrize("body", [{"question": ""}, {"question": "x" * 301}, {"question": "ok", "lang": "fr"}, {}])
def test_a_silly_question_is_refused(client, body):
    event = create(client)

    assert post(client, event, "ask", body).status_code == 422


# --- every query of the catalog reads one Event --------------------------------------------------------


NODE_PATTERN = re.compile(r"\((\w*):(Performance|Tribe|NoteEvent)\b\s*(\{[^}]*\})?\)")


def test_every_pattern_of_every_catalog_query_names_the_event():
    for query_id, spec in ask.CATALOG.items():
        patterns = NODE_PATTERN.findall(spec["cypher"])
        assert patterns, query_id
        for var, label, props in patterns:
            assert "eventId: $eventId" in props, f"{query_id}: ({var}:{label}) is not scoped to the Event"


def test_a_question_about_one_event_never_returns_data_of_another(client, model):
    a, _ = ran_event(client, ("Alfa1", "Alfa2", "Alfa3", "Alfa4"), "A")
    b, _ = ran_event(client, ("Bravo1", "Bravo2", "Bravo3"), "B")
    before = cypher("MATCH (n) RETURN count(n) AS n")

    for query_id, spec in ask.CATALOG.items():
        # Blank names match every Performance the query is allowed to see, so any leak shows up.
        model.answer = route_to(query_id, include_bots=True, **{p: "" for p in spec["params"]})
        result = ask_event(client, a)
        assert result.status_code == 200, query_id
        body = result.json()
        assert body["queryId"] == query_id
        assert body["rows"], query_id
        assert not any("Bravo" in text for text in strings(body["rows"])), f"{query_id} leaked Event B"
        model.answer = route_to(query_id, include_bots=True, **{p: "" for p in spec["params"]})
        assert not any("Alfa" in text for text in strings(ask_event(client, b).json()["rows"])), f"{query_id} leaked Event A"

    assert cypher("MATCH (n) RETURN count(n) AS n") == before


def test_the_counts_of_the_questions_are_the_counts_of_the_event(client, model):
    a, _ = ran_event(client, ("Alfa1", "Alfa2", "Alfa3", "Alfa4"), "A")
    ran_event(client, ("Bravo1", "Bravo2", "Bravo3"), "B")

    model.answer = route_to("numbers")
    numbers = ask_event(client, a).json()["rows"][0]
    model.answer = route_to("favorite_note")
    notes = ask_event(client, a).json()["rows"]
    model.answer = route_to("tribes_summary", include_bots=True)
    tribes = ask_event(client, a).json()["rows"]

    assert numbers["people"] == 4 and numbers["notes"] == 32
    assert sum(r["times"] for r in notes) == 32
    in_tribes = cypher("MATCH (p:Performance {eventId: $e})-[:IN_TRIBE {mode: 'full'}]->() RETURN count(p) AS n", e=a["eventCode"])
    assert sum(r["members"] for r in tribes) == in_tribes[0]["n"]


# --- without a model, the rules answer -----------------------------------------------------------------


def test_without_a_model_a_question_is_routed_by_keywords_and_answered_by_a_template(client):
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))

    body = ask_event(client, event, "Quem foi a pessoa mais original?").json()

    assert body["queryId"] == "most_original"
    assert body["answer"] and "original" in body["answer"].lower()
    assert body["llmLimited"] is False


def test_the_answer_comes_in_english_when_asked(client):
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))

    body = ask_event(client, event, "How many people are there?", "en").json()

    assert body["queryId"] == "numbers"
    assert body["answer"].startswith("So far")


def test_an_event_with_no_results_says_so_instead_of_failing(client):
    event = create(client)

    body = ask_event(client, event, "Quem foi a pessoa mais original?").json()

    assert body["rows"] == []
    assert "FastPath" in body["answer"]


def test_a_model_that_answers_is_used_for_the_routing_and_the_words(client, model):
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))
    model.answer = route_to("numbers", answer="Quatro pessoas tocaram.")

    body = ask_event(client, event, "blablabla").json()

    assert body["queryId"] == "numbers" and body["answer"] == "Quatro pessoas tocaram."
    assert len(model.calls) == 2


def test_a_model_that_picks_a_query_outside_the_catalog_is_ignored(client, model):
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))
    model.answer = route_to("MATCH (n) DETACH DELETE n", answer="ok")

    body = ask_event(client, event, "Quem foi a pessoa mais original?").json()

    assert body["queryId"] == "most_original"
    assert cypher("MATCH (p:Performance {eventId: $e}) RETURN count(p) AS n", e=event["eventCode"])[0]["n"] > 0


def test_a_model_that_fails_leaves_the_template_answer(client, model):
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))

    def broken(system, user):
        raise RuntimeError("provider down")

    model.answer = broken
    body = ask_event(client, event, "Quem foi a pessoa mais original?").json()

    assert body["queryId"] == "most_original" and "original" in body["answer"].lower()


@pytest.mark.parametrize("garbage", [None, [], "texto", {"answer": ""}])
def test_a_model_that_answers_garbage_leaves_the_template_answer(client, model, garbage):
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))
    model.answer = lambda system, user: garbage

    body = ask_event(client, event, "Quem foi a pessoa mais original?").json()

    assert "original" in body["answer"].lower()


@pytest.mark.parametrize("settings", [make_settings(ai_timeout_seconds=1)])
def test_a_model_that_takes_too_long_is_cut_and_the_template_answers(client, model, settings):
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))

    def slow(system, user):
        time.sleep(4)
        return {"answer": "tarde demais"}

    model.answer = slow
    started = time.monotonic()
    body = ask_event(client, event, "Quem foi a pessoa mais original?").json()
    elapsed = time.monotonic() - started

    assert elapsed < 3.5, "two calls of at most 1 s each"
    assert "tarde demais" not in body["answer"] and "original" in body["answer"].lower()


# --- the call limit of the Event ---------------------------------------------------------------------


@pytest.mark.parametrize("settings", [make_settings(max_llm_calls_per_event=1)])
def test_over_the_call_limit_the_answer_uses_the_template_and_says_so(client, model, settings):
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))
    model.answer = route_to("numbers", answer="texto do modelo")

    body = ask_event(client, event, "quantos?").json()

    assert body["llmLimited"] is True
    assert body["queryId"] == "numbers"  # the routing used the only call
    assert body["answer"].startswith("Até agora") and "texto do modelo" not in body["answer"]
    assert len(model.calls) == 1
    assert cypher("MATCH (e:Event {id: $e}) RETURN e.llmCalls AS n", e=event["eventCode"])[0]["n"] == 1


@pytest.mark.parametrize("settings", [make_settings(max_llm_calls_per_event=2)])
def test_the_limit_of_one_event_does_not_use_up_the_calls_of_another(client, model, settings):
    a, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"), "A")
    b, _ = ran_event(client, ("Eva", "Fabi", "Gil", "Hugo"), "B")
    model.answer = route_to("numbers", answer="do modelo")

    first_a = ask_event(client, a).json()
    second_a = ask_event(client, a).json()
    first_b = ask_event(client, b).json()

    assert first_a["llmLimited"] is False and first_a["answer"] == "do modelo"
    assert second_a["llmLimited"] is True and second_a["answer"] != "do modelo"
    assert first_b["llmLimited"] is False and first_b["answer"] == "do modelo"
    calls = {x["eventCode"]: cypher("MATCH (e:Event {id: $e}) RETURN e.llmCalls AS n", e=x["eventCode"])[0]["n"] for x in (a, b)}
    assert calls == {a["eventCode"]: 2, b["eventCode"]: 2}


# --- what the model is told ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "settings",
    [make_settings(openai_api_key="sk-segredo-do-teste", neo4j_password="testpassword", max_llm_calls_per_event=500)],
)
def test_the_model_never_sees_another_event_nor_a_credential(client, model, settings):
    a, _ = ran_event(client, ("Alfa1", "Alfa2", "Alfa3", "Alfa4"), "A")
    b, ids_b = ran_event(client, ("Bravo1", "Bravo2", "Bravo3"), "B")
    model.calls.clear()
    model.answer = route_to("tribes_summary", include_bots=True)

    ask_event(client, a, "me fala das tribos")
    model.answer = route_to("numbers")
    ask_event(client, a, "quantos?", "en")
    people_a = cypher("MATCH (p:Performance {eventId: $e}) WHERE NOT p.isBot RETURN p.id AS id", e=a["eventCode"])
    post(client, a, "explain", {"a": people_a[0]["id"], "b": people_a[1]["id"]})
    model.answer = lambda system, user: {"title": "x", "text": "y", "title_en": "x", "text_en": "y",
                                         "notes": [{"note": NOTE_NAMES[i % 8], "t": i * 200} for i in range(8)]}
    post(client, a, "compose", {"tribeId": tribe_ids(a)[0]})

    assert model.calls, "the model should have been called"
    prompts = "\n".join(system + "\n" + user for system, user in model.calls)
    secrets = ["Bravo", b["eventCode"], b["presenterCode"], a["presenterCode"], "sk-segredo-do-teste", "testpassword", *ids_b.values()]
    for secret in secrets:
        assert secret not in prompts, f"the prompt carried {secret!r}"
    assert "Alfa" in prompts


# --- explain -----------------------------------------------------------------------------------------


def explain(client, event, a, b, **extra):
    return post(client, event, "explain", {"a": a, "b": b, **extra})


def test_explain_needs_the_presenter_code(client):
    event, ids = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))

    response = client.post(f"/api/events/{event['eventCode']}/explain", json={"a": ids["Ana"], "b": ids["Bia"]})

    assert response.status_code == 403


def test_explain_gives_scores_and_a_verdict_and_a_text(client):
    event, ids = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))

    body = explain(client, event, ids["Ana"], ids["Bia"]).json()

    assert set(body["scores"]) == {"cosine", "euclidean", "score"}
    assert body["verdict"]["label"] and body["text"]
    assert body["llmLimited"] is False


def test_explain_uses_the_model_text_when_there_is_one(client, model):
    event, ids = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))
    model.answer = lambda system, user: {"text": "Ana e Bia dançam juntas."}

    body = explain(client, event, ids["Ana"], ids["Bia"], mode="notes").json()

    assert body["text"] == "Ana e Bia dançam juntas."


def test_explain_cannot_reach_a_performance_of_another_event(client):
    a, ids_a = ran_event(client, ("Ana", "Bia", "Caio", "Davi"), "A")
    _, ids_b = ran_event(client, ("Eva", "Fabi", "Gil", "Hugo"), "B")

    for pair in ((ids_a["Ana"], ids_b["Eva"]), (ids_b["Eva"], ids_b["Fabi"])):
        response = explain(client, a, *pair)
        assert response.status_code == 404 and response.json()["detail"] == "i18n:performance_not_found"


def test_the_text_explain_saves_stays_in_its_event(client, model):
    a, ids_a = ran_event(client, ("Ana", "Bia", "Caio", "Davi"), "A")
    b, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"), "B")
    model.answer = lambda system, user: {"text": "texto salvo"}
    pair = cypher(
        "MATCH (x:Performance {eventId: $e})-[s:SIMILAR_TO {mode: 'full'}]->(y:Performance {eventId: $e}) "
        "RETURN x.id AS a, y.id AS b LIMIT 1", e=a["eventCode"])[0]

    # a pair the run linked as neighbours caches the text; a pair that is not linked is only computed
    explain(client, a, pair["a"], pair["b"])

    saved = cypher("MATCH (:Performance {eventId: $e})-[s:SIMILAR_TO]->() WHERE s.explanation = 'texto salvo' RETURN count(s) AS n", e=b["eventCode"])
    assert saved[0]["n"] == 0


@pytest.mark.parametrize("body", [{"mode": "weird"}, {"lang": "fr"}])
def test_explain_refuses_an_unknown_mode_or_language(client, body):
    event, ids = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))

    assert explain(client, event, ids["Ana"], ids["Bia"], **body).status_code == 422


# --- compose -----------------------------------------------------------------------------------------


def compose(client, event, tribe):
    return post(client, event, "compose", {"tribeId": tribe})


def test_compose_needs_the_presenter_code(client):
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))

    response = client.post(f"/api/events/{event['eventCode']}/compose", json={"tribeId": tribe_ids(event)[0]})

    assert response.status_code == 403


def test_compose_adds_a_generated_melody_to_this_event_only(client):
    a, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"), "A")
    b, _ = ran_event(client, ("Eva", "Fabi", "Gil", "Hugo"), "B")
    count = "MATCH (p:Performance {eventId: $e}) RETURN count(p) AS n"
    before_a, before_b = (cypher(count, e=x["eventCode"])[0]["n"] for x in (a, b))
    tribe = tribe_ids(a)[0]

    body = compose(client, a, tribe).json()

    assert body["targetTribe"] == tribe and body["generatedBy"] == "template"
    assert cypher(count, e=a["eventCode"])[0]["n"] == before_a + 1
    assert cypher(count, e=b["eventCode"])[0]["n"] == before_b
    stored = cypher("MATCH (p:Performance {id: $id}) RETURN p.eventId AS e, p.isGenerated AS g", id=body["performanceId"])
    assert stored == [{"e": a["eventCode"], "g": True}]
    wired = cypher(
        "MATCH (p:Performance {id: $id})-[r]->(n) RETURN DISTINCT n.eventId AS e, labels(n)[0] AS l",
        id=body["performanceId"])
    assert {(r["e"], r["l"]) for r in wired if r["l"] != "Note"} <= {(a["eventCode"], "Tribe"), (a["eventCode"], "Performance"), (a["eventCode"], "NoteEvent")}
    assert all(neighbour["target"] for neighbour in body["neighbors"])
    # it sits in one Tribe per mode, and those are this Event's Tribes
    tribes = cypher(
        "MATCH (:Performance {id: $id})-[r:IN_TRIBE]->(t:Tribe) RETURN r.mode AS mode, t.id AS id, t.eventId AS e ORDER BY mode",
        id=body["performanceId"])
    assert [(t["mode"], t["e"]) for t in tribes] == [("full", a["eventCode"]), ("notes", a["eventCode"])]
    assert {t["id"] for t in tribes if t["mode"] == "full"} == {body["landedTribe"]}
    assert body["landedInTarget"] is (body["landedTribe"] == tribe)


def test_a_second_composition_works_after_the_first(client):
    """The first melody is now part of the Event: placing the next one has to read it back."""
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))
    tribe = tribe_ids(event)[0]

    first, second = compose(client, event, tribe), compose(client, event, tribe)

    assert first.status_code == second.status_code == 200
    assert first.json()["performanceId"] != second.json()["performanceId"]


def payload_of(user):
    return json.loads(user.split("Dados (JSON):\n", 1)[1])


def melody(count, last_ms, first=0):
    """`count` notes evenly spread up to `last_ms`, as the model would write them."""
    step = last_ms / max(count - 1, 1)
    return [{"note": NOTE_NAMES[(first + i) % 8], "t": round(i * step)} for i in range(count)]


def composed(notes):
    return {"title": "Hino", "text": "Para a tribo.", "title_en": "Anthem", "text_en": "For the tribe.", "notes": notes}


def on_target(system, user):
    target = payload_of(user)["target"]
    return composed(melody(target["noteCount"], target["lastNoteMs"]))


def off_target(system, user):
    target = payload_of(user)["target"]
    return composed(melody(target["noteCount"] * 3, target["lastNoteMs"]))


def lands_in(monkeypatch, tribe):
    """FastPath puts every new melody in `tribe`. A made-up melody has the Tribe's numbers but not its notes, so
    where it really lands depends on the run; the placement itself is covered by the tests that pass `lands`."""
    index = cypher("MATCH (t:Tribe {id: $id}) RETURN t.index AS i", id=tribe)[0]["i"]
    real = analytics.place

    def place(*args):
        xy, _, neighbors = real(*args)
        return xy, index, neighbors

    monkeypatch.setattr(analytics, "place", place)


def test_compose_uses_the_model_melody_when_it_fits_the_tribe(client, model, monkeypatch):
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))
    tribe = tribe_ids(event)[0]
    lands_in(monkeypatch, tribe)
    model.answer = on_target

    body = compose(client, event, tribe).json()

    target = payload_of(model.calls[0][1])["target"]
    assert body["generatedBy"] == "llm" and body["title"] == "Hino" and len(body["notes"]) == target["noteCount"]
    assert len(model.calls) == 1


def test_compose_gives_the_model_the_tribe_averages_and_its_notes_by_name(client, model):
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))
    tribe = tribe_ids(event)[0]
    model.answer = on_target

    compose(client, event, tribe)

    facts = json.loads(cypher("MATCH (t:Tribe {id: $id}) RETURN t.factsJson AS f", id=tribe)[0]["f"])
    sent = payload_of(model.calls[0][1])
    assert sent["target"] == llm.compose_target(facts)
    assert sent["tribe"]["facts"]["favoriteNotes"] and set(sent["tribe"]["facts"]["favoriteNotes"]) <= set(NOTE_NAMES)


def test_compose_asks_once_more_when_the_melody_misses_the_tribe(client, model, monkeypatch):
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))
    tribe = tribe_ids(event)[0]
    lands_in(monkeypatch, tribe)
    answers = iter([off_target, on_target])
    model.answer = lambda system, user: next(answers)(system, user)

    body = compose(client, event, tribe).json()

    assert body["generatedBy"] == "llm" and len(model.calls) == 2
    assert "tentativa anterior" in model.calls[1][1]


def test_a_melody_that_misses_the_tribe_twice_becomes_a_variation_of_a_member(client, model):
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))
    model.answer = off_target

    body = compose(client, event, tribe_ids(event)[0]).json()

    examples = payload_of(model.calls[0][1])["examples"]
    assert body["generatedBy"] == "template" and len(model.calls) == 2
    assert "não acertou" in body["text"]
    assert len(body["notes"]) in {len(example) for example in examples}


def test_earlier_compositions_are_never_examples(client, model):
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))
    model.answer = on_target
    first = compose(client, event, tribe_ids(event)[0]).json()
    model.calls.clear()

    compose(client, event, first["landedTribe"])

    written = [{"note": NOTE_NAMES[n["code"]], "t": round(n["t"])} for n in first["notes"]]
    assert written not in payload_of(model.calls[0][1])["examples"]


def stored_vectors_from_another_grid(event):
    """What an AGA run leaves behind: vectors drawn from random vectors other than the NumPy ones."""
    rng = np.random.default_rng(7)
    for row in cypher("MATCH (p:Performance {eventId: $e}) WHERE p.emb_full IS NOT NULL RETURN p.id AS id", e=event["eventCode"]):
        cypher("MATCH (p:Performance {id: $id}) SET p.emb_full = $f, p.emb_notes = $n", id=row["id"],
               f=rng.normal(size=64).tolist(), n=rng.normal(size=64).tolist())


def test_a_new_melody_is_placed_among_members_embedded_the_same_way(client):
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))
    stored_vectors_from_another_grid(event)
    scope = EventScope(event["eventCode"])

    cache = pipeline._load_cache(scope)

    notes = {p["id"]: p["notes"] for p in scope.fetch_performances()}
    for mode in ("full", "notes"):
        expected = np.vstack([fastpath_local.embed(notes[i], settings.fastpath(mode)) for i in cache["ids"]])
        assert np.allclose(cache["results"][mode]["matrix"], expected)


def test_a_duel_with_a_composition_compares_both_in_the_composition_space(client, model):
    event, ids = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))
    model.answer = on_target
    composition = compose(client, event, tribe_ids(event)[0]).json()
    stored_vectors_from_another_grid(event)
    neighbours = {n["target"] for n in composition["neighbors"]} | {composition["performanceId"]}
    everyone = cypher("MATCH (p:Performance {eventId: $e}) RETURN p.id AS id", e=event["eventCode"])
    other = next(row["id"] for row in everyone if row["id"] not in neighbours)

    scores = explain(client, event, composition["performanceId"], other).json()["scores"]

    notes = {p["id"]: p["notes"] for p in EventScope(event["eventCode"]).fetch_performances()}
    a, b = (fastpath_local.embed(notes[pid], settings.fastpath("full")) for pid in (composition["performanceId"], other))
    assert scores["cosine"] == pytest.approx(float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b))), abs=1e-4)


def test_a_melody_fastpath_would_put_in_another_tribe_is_asked_again_then_replaced(model):
    tribe = {"name": "Tribo", "facts": {"avgNoteCount": 10, "avgNotesPerSecond": 2.0, "commonTags": [], "favoriteNotes": []}}
    examples = [melody(10, 4500), melody(11, 5000, first=3)]
    model.answer = on_target
    variations_tried = []

    def lands(notes):
        variations_tried.append(notes)
        return len(variations_tried) > 2

    result = llm.compose(tribe, examples, None, lands)

    assert result["generatedBy"] == "template" and len(model.calls) == 2
    assert "outra tribo" in model.calls[1][1]
    assert result["notes"] == variations_tried[2]


def test_the_tribe_check_uses_note_count_and_pace():
    target = {"noteCount": 10, "notesPerSecond": 2.0, "lastNoteMs": 5000}

    def as_codes(notes):
        return [{"t": n["t"], "code": NOTE_NAMES.index(n["note"])} for n in notes]

    assert llm.fits_tribe(as_codes(melody(10, 5000)), target)
    assert llm.fits_tribe(as_codes(melody(12, 5500)), target)
    assert not llm.fits_tribe(as_codes(melody(13, 6500)), target)
    assert not llm.fits_tribe(as_codes(melody(10, 3000)), target)


def test_compose_cannot_use_a_tribe_of_another_event(client):
    a, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"), "A")
    b, _ = ran_event(client, ("Eva", "Fabi", "Gil", "Hugo"), "B")

    response = compose(client, a, tribe_ids(b)[0])

    assert response.status_code == 404 and response.json()["detail"] == "i18n:tribe_not_found"


def test_compose_before_a_run_says_to_run_first(client):
    event = create(client)

    response = compose(client, event, "full-0")

    assert response.status_code == 400 and response.json()["detail"] == "i18n:run_first"


def test_a_closed_event_does_not_compose(client):
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))
    tribe = tribe_ids(event)[0]
    assert client.post(f"/api/events/{event['eventCode']}/close", headers=presenter(event["presenterCode"])).status_code == 200

    response = compose(client, event, tribe)

    assert response.status_code == 409 and response.json()["detail"] == "i18n:event_closed"


@pytest.mark.parametrize("settings", [make_settings(max_performances_per_event=4 + len(bots.make_bots(1)))])
def test_an_event_full_of_performances_does_not_compose(client, settings):
    """4 people and the Echoes of `seed(1)` fill the Event to its limit exactly."""
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))
    tribe = tribe_ids(event)[0]

    response = compose(client, event, tribe)

    assert response.status_code == 409 and response.json()["detail"] == "i18n:event_full"


def test_asking_and_explaining_still_work_on_a_closed_event(client):
    event, ids = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))
    assert client.post(f"/api/events/{event['eventCode']}/close", headers=presenter(event["presenterCode"])).status_code == 200

    assert ask_event(client, event, "Quantas pessoas?").status_code == 200
    assert explain(client, event, ids["Ana"], ids["Bia"]).status_code == 200


def test_an_expired_event_answers_like_one_that_does_not_exist(client):
    event, _ = ran_event(client, ("Ana", "Bia", "Caio", "Davi"))
    cypher("MATCH (e:Event {id: $e}) SET e.lastActivityAt = datetime() - duration({days: 400})", e=event["eventCode"])

    assert ask_event(client, event).status_code == 403


# --- the switch point ---------------------------------------------------------------------------------


def test_the_default_provider_is_the_openai_compatible_one_and_needs_a_key(client):
    assert ai.adapter().name == "openai"
    assert ai.enabled() is False


@pytest.mark.parametrize("settings", [make_settings(ai_provider="nobody")])
def test_an_unknown_provider_turns_the_model_off_instead_of_breaking_the_stage(client, settings):
    assert ai.enabled() is False
    assert ai.complete_json("s", "u", 0.1) is None

    event = create(client)
    assert ask_event(client, event).status_code == 200


def test_the_fake_adapter_records_what_it_was_asked(client):
    fake = FakeAdapter(lambda system, user: {"ok": True})
    ai.use(fake)
    try:
        assert ai.complete_json("sistema", "usuário", 0.2) == {"ok": True}
    finally:
        ai.reset()

    assert fake.calls == [("sistema", "usuário")]


def test_echo_names_read_in_english_under_the_new_and_the_old_archetype_name():
    from app.i18n import bot_name

    assert bots.make_bots(per_archetype=1)[0]["name"] == "Eco Ligeiro 1"
    assert bot_name("Eco Ligeiro 3", "en") == "Echo Burst 3"
    assert bot_name("Eco Rajada 3", "en") == "Echo Burst 3"
