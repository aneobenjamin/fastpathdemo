from __future__ import annotations

import re
import uuid
from typing import Any, Literal

from neo4j import GraphDatabase
from neo4j.exceptions import ConstraintError

from .config import OBSERVATION_TIME, settings
from .notes import NOTES

_driver = None


def driver():
    global _driver
    if _driver is None:
        _driver = GraphDatabase.driver(settings.neo4j_uri, auth=(settings.neo4j_user, settings.neo4j_password))
    return _driver


def close() -> None:
    """Drops the cached driver so the next call connects with the current settings."""
    global _driver
    if _driver is not None:
        _driver.close()
        _driver = None


def run(query: str, **params: Any) -> list[dict]:
    records, _, _ = driver().execute_query(query, params, database_=settings.neo4j_database)
    return [r.data() for r in records]


def ensure_schema() -> None:
    run("CREATE CONSTRAINT performance_id IF NOT EXISTS FOR (p:Performance) REQUIRE p.id IS UNIQUE")
    run("CREATE CONSTRAINT note_code IF NOT EXISTS FOR (n:Note) REQUIRE n.code IS UNIQUE")
    run("CREATE CONSTRAINT tribe_id IF NOT EXISTS FOR (t:Tribe) REQUIRE t.id IS UNIQUE")
    run("CREATE INDEX note_event_perf IF NOT EXISTS FOR (e:NoteEvent) ON (e.perfId)")
    run("CREATE CONSTRAINT event_id IF NOT EXISTS FOR (e:Event) REQUIRE e.id IS UNIQUE")
    run("CREATE INDEX performance_event IF NOT EXISTS FOR (p:Performance) ON (p.eventId)")
    run("CREATE INDEX note_event_event IF NOT EXISTS FOR (e:NoteEvent) ON (e.eventId)")
    run("CREATE INDEX tribe_event IF NOT EXISTS FOR (t:Tribe) ON (t.eventId)")
    run(
        "UNWIND $notes AS n MERGE (note:Note {code: n.code}) SET note.name = n.name, note.label = n.label",
        notes=NOTES,
    )


CREATE_PERFORMANCE = """
CREATE (p:Performance {
  id: $id, name: $name, createdAt: datetime(), durationMs: $durationMs,
  noteCount: size($notes), obsTime: $obsTime,
  isBot: $isBot, isGenerated: $isGenerated, archetype: $archetype
})
WITH p
UNWIND range(0, size($notes) - 1) AS i
WITH p, i, $notes[i] AS n
MATCH (note:Note {code: n.code})
CREATE (e:NoteEvent {t: n.t, noteCode: n.code, seq: i, perfId: p.id})
CREATE (e)-[:OF_NOTE]->(note)
WITH p, e ORDER BY e.seq
WITH p, collect(e) AS events
CALL (p, events) {
  WITH p, events[0] AS first
  CREATE (p)-[:FIRST_EVENT]->(first)
}
CALL (events) {
  UNWIND range(0, size(events) - 2) AS i
  WITH events[i] AS a, events[i + 1] AS b
  CREATE (a)-[:NEXT_EVENT]->(b)
}
RETURN p.id AS id
"""


def create_performance(
    name: str,
    notes: list[dict],
    *,
    is_bot: bool = False,
    is_generated: bool = False,
    archetype: str | None = None,
    perf_id: str | None = None,
) -> str:
    perf_id = perf_id or str(uuid.uuid4())
    notes = sorted(notes, key=lambda n: n["t"])
    run(
        CREATE_PERFORMANCE,
        id=perf_id,
        name=name,
        notes=[{"t": float(n["t"]), "code": int(n["code"])} for n in notes],
        durationMs=float(notes[-1]["t"]) if notes else 0.0,
        obsTime=float(OBSERVATION_TIME),
        isBot=is_bot,
        isGenerated=is_generated,
        archetype=archetype,
    )
    return perf_id


def fetch_performances() -> list[dict]:
    rows = run(
        """
        MATCH (p:Performance)
        CALL (p) {
          MATCH (e:NoteEvent {perfId: p.id})
          WITH e ORDER BY e.seq
          RETURN collect({t: e.t, code: e.noteCode}) AS notes
        }
        RETURN p {
          .id, .name, .isBot, .isGenerated, .archetype, .durationMs, .noteCount,
          .profileTitle, .profileText, .profileTitle_en, .profileText_en, .name_en, .originality,
          .x_full, .y_full, .x_notes, .y_notes, .tribe_full, .tribe_notes,
          createdAt: toString(p.createdAt), nodeId: id(p)
        } AS p, notes
        ORDER BY p.createdAt
        """
    )
    return [{**r["p"], "notes": r["notes"]} for r in rows if r["notes"]]


def fetch_embeddings() -> dict[str, dict[str, list[float]]]:
    rows = run("MATCH (p:Performance) WHERE p.emb_full IS NOT NULL RETURN p.id AS id, p.emb_full AS full, p.emb_notes AS notes")
    return {r["id"]: {"full": r["full"], "notes": r["notes"]} for r in rows}


def fetch_tribes() -> list[dict]:
    return [r["t"] for r in run("MATCH (t:Tribe) RETURN t {.*} AS t ORDER BY t.mode, t.index")]


def fetch_similar() -> list[dict]:
    return run(
        """
        MATCH (a:Performance)-[s:SIMILAR_TO]->(b:Performance)
        RETURN a.id AS source, b.id AS target, s.mode AS mode, s.rank AS rank,
               s.cosine AS cosine, s.euclidean AS euclidean, s.score AS score,
               s.explanation AS explanation, s.explanation_en AS explanation_en
        """
    )


def save_explanation(source: str, target: str, mode: str, text: str, lang: str = "pt") -> None:
    prop = "explanation_en" if lang == "en" else "explanation"
    run(
        f"""
        MATCH (:Performance {{id: $a}})-[s:SIMILAR_TO {{mode: $mode}}]-(:Performance {{id: $b}})
        SET s.{prop} = $text
        """,
        a=source,
        b=target,
        mode=mode,
        text=text,
    )


# ---------------------------------------------------------------------------
# Events
#
# Everything below works on ONE Event. `EventScope.run` is the only way these queries reach the database:
# it injects `$eventId` and refuses a query that does not use it, so a forgotten filter cannot leak
# another Event's data. The queries above this line are the older, global ones; they move behind a scope
# as each route becomes Event-aware, and a test lists the routes that still use them.
# ---------------------------------------------------------------------------

# No 0/1/I/L/O, so a code read aloud or from a projected QR is hard to mistype.
EVENT_ID_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
EVENT_ID_LENGTH = 8
_EVENT_ID = re.compile(f"[{re.escape(EVENT_ID_ALPHABET)}]{{{EVENT_ID_LENGTH}}}")


def is_event_id(value: object) -> bool:
    return isinstance(value, str) and _EVENT_ID.fullmatch(value) is not None


CREATE_EVENT_PERFORMANCE = """
MATCH (ev:Event {id: $eventId})
SET ev.lastActivityAt = datetime()
CREATE (p:Performance {
  id: $id, eventId: $eventId, name: $name, createdAt: datetime(), durationMs: $durationMs,
  noteCount: size($notes), obsTime: $obsTime,
  isBot: $isBot, isGenerated: $isGenerated, archetype: $archetype
})
WITH p
UNWIND range(0, size($notes) - 1) AS i
WITH p, i, $notes[i] AS n
MATCH (note:Note {code: n.code})
CREATE (e:NoteEvent {t: n.t, noteCode: n.code, seq: i, perfId: p.id, eventId: $eventId})
CREATE (e)-[:OF_NOTE]->(note)
WITH p, e ORDER BY e.seq
WITH p, collect(e) AS events
CALL (p, events) {
  WITH p, events[0] AS first
  CREATE (p)-[:FIRST_EVENT]->(first)
}
CALL (events) {
  UNWIND range(0, size(events) - 2) AS i
  WITH events[i] AS a, events[i + 1] AS b
  CREATE (a)-[:NEXT_EVENT]->(b)
}
RETURN p.id AS id
"""


def expired_event_ids(days: int, limit: int) -> list[str]:
    """Ids of Events nobody touched for `days` days, oldest first. The one query that looks across Events (the cleanup)."""
    rows = run(
        "MATCH (e:Event) WHERE coalesce(e.lastActivityAt, e.createdAt) < datetime() - duration({days: $days}) "
        "RETURN e.id AS id ORDER BY coalesce(e.lastActivityAt, e.createdAt) LIMIT $limit",
        days=days,
        limit=limit,
    )
    return [r["id"] for r in rows if is_event_id(r["id"])]


def events_created_since(hours: int) -> int:
    """How many Events (any Presenter) were created in the last `hours` hours. Used by the daily creation limit."""
    return run(
        "MATCH (e:Event) WHERE e.createdAt > datetime() - duration({hours: $hours}) RETURN count(e) AS n", hours=hours
    )[0]["n"]


class EventScope:
    """The only door to an Event's data."""

    def __init__(self, event_id: str):
        if not is_event_id(event_id):
            raise ValueError("invalid event id")
        self.event_id = event_id

    def run(self, query: str, **params: Any) -> list[dict]:
        if "$eventId" not in query:
            raise ValueError("an Event query must filter by $eventId")
        if "eventId" in params:
            raise ValueError("eventId is injected by the scope")
        return run(query, eventId=self.event_id, **params)

    def create(self, title: str, presenter_hash: str) -> bool:
        """False when the id is already taken (the caller picks another code)."""
        try:
            self.run(
                "CREATE (e:Event {id: $eventId, title: $title, presenterHash: $presenterHash, status: 'open', "
                "createdAt: datetime(), lastActivityAt: datetime()})",
                title=title,
                presenterHash=presenter_hash,
            )
        except ConstraintError:
            return False
        return True

    def get(self) -> dict | None:
        """The Event, with `expired` true when nobody touched it for the retention period (it is about to be purged)."""
        rows = self.run(
            """
            MATCH (e:Event {id: $eventId})
            OPTIONAL MATCH (p:Performance {eventId: $eventId}) WHERE NOT p.isBot AND NOT p.isGenerated
            RETURN e {.id, .title, .status, createdAt: toString(e.createdAt), lastActivityAt: toString(e.lastActivityAt)} AS event,
                   coalesce(e.lastActivityAt, e.createdAt) < datetime() - duration({days: $days}) AS expired,
                   count(p) AS performances
            """,
            days=settings.event_retention_days,
        )
        return {**rows[0]["event"], "performances": rows[0]["performances"], "expired": rows[0]["expired"]} if rows else None

    def presenter_hash(self) -> str | None:
        """The stored hash, or None when there is no such Event or it expired (an expired Event cannot be opened or reopened)."""
        rows = self.run(
            "MATCH (e:Event {id: $eventId}) "
            "WHERE coalesce(e.lastActivityAt, e.createdAt) >= datetime() - duration({days: $days}) "
            "RETURN e.presenterHash AS hash",
            days=settings.event_retention_days,
        )
        return rows[0]["hash"] if rows else None

    def set_status(self, status: Literal["open", "closed"]) -> bool:
        """Opens or closes the Event. Opening counts as activity. False when there is no such Event."""
        if status not in ("open", "closed"):
            raise ValueError(status)
        rows = self.run(
            """
            MATCH (e:Event {id: $eventId})
            SET e.status = $status,
                e.closedAt = CASE $status WHEN 'closed' THEN datetime() ELSE null END,
                e.lastActivityAt = CASE $status WHEN 'open' THEN datetime() ELSE e.lastActivityAt END
            RETURN e.id AS id
            """,
            status=status,
        )
        return bool(rows)

    def purge(self, batch_size: int) -> None:
        """Deletes the Event and everything of it, in small transactions: NoteEvent, Performance, Tribe, then the Event.

        Never touches `Note` (shared by all Events) and never another Event's nodes: every statement filters by $eventId.
        """
        for label in ("NoteEvent", "Performance", "Tribe"):
            while True:
                rows = self.run(
                    f"MATCH (n:{label} {{eventId: $eventId}}) WITH n LIMIT $batch DETACH DELETE n RETURN count(*) AS deleted",
                    batch=batch_size,
                )
                if rows[0]["deleted"] == 0:
                    break
        self.run("MATCH (e:Event {id: $eventId}) DETACH DELETE e")

    def spend_llm_call(self, limit: int) -> bool:
        """Counts one language-model call against this Event, atomically. False when the Event used up its calls."""
        rows = self.run(
            """
            MATCH (e:Event {id: $eventId}) WHERE coalesce(e.llmCalls, 0) < $limit
            SET e.llmCalls = coalesce(e.llmCalls, 0) + 1
            RETURN e.llmCalls AS calls
            """,
            limit=limit,
        )
        return bool(rows)

    def touch(self) -> None:
        self.run("MATCH (e:Event {id: $eventId}) SET e.lastActivityAt = datetime()")

    def add_performance(
        self,
        name: str,
        notes: list[dict],
        *,
        is_bot: bool = False,
        is_generated: bool = False,
        archetype: str | None = None,
    ) -> str | None:
        """Stores a Performance in this Event. Returns its new id, or None when the Event does not exist."""
        perf_id = str(uuid.uuid4())
        notes = sorted(notes, key=lambda n: n["t"])
        rows = self.run(
            CREATE_EVENT_PERFORMANCE,
            id=perf_id,
            name=name,
            notes=[{"t": float(n["t"]), "code": int(n["code"])} for n in notes],
            durationMs=float(notes[-1]["t"]) if notes else 0.0,
            obsTime=float(OBSERVATION_TIME),
            isBot=is_bot,
            isGenerated=is_generated,
            archetype=archetype,
        )
        return perf_id if rows else None

    def my_result(self, performance_id: str) -> dict | None:
        """What one Participant sees about their own Performance. None when it is not in this Event."""
        rows = self.run(
            """
            MATCH (p:Performance {id: $id, eventId: $eventId})
            OPTIONAL MATCH (p)-[:IN_TRIBE {mode: 'full'}]->(t:Tribe)
            OPTIONAL MATCH (p)-[s:SIMILAR_TO {mode: 'full', rank: 1}]->(m:Performance)
            RETURN p.profileTitle AS profileTitle, p.profileText AS profileText,
                   p.profileTitle_en AS profileTitle_en, p.profileText_en AS profileText_en, p.originality AS originality,
                   p.notesPerSecond AS notesPerSecond, t.name AS tribeName, t.description AS tribeDescription,
                   t.name_en AS tribeName_en, t.description_en AS tribeDescription_en, t.id AS tribeId,
                   m.name AS soulmate, m.isBot AS soulmateIsBot, s.score AS score
            """,
            id=performance_id,
        )
        return rows[0] if rows else None

    # --- what the Stage reads and what the Presenter controls ------------------------------------

    def lobby(self) -> dict:
        rows = self.run(
            """
            MATCH (p:Performance {eventId: $eventId}) WHERE NOT p.isBot AND NOT p.isGenerated
            WITH p ORDER BY p.createdAt DESC
            WITH collect(p {.id, .name, .noteCount, createdAt: toString(p.createdAt)}) AS people
            RETURN size(people) AS count, people[0..24] AS recent
            """
        )
        bots = self.run("MATCH (p:Performance {eventId: $eventId}) WHERE p.isBot RETURN count(p) AS c")[0]["c"]
        notes = self.run("MATCH (e:NoteEvent {eventId: $eventId}) RETURN count(e) AS c")[0]["c"]
        return {**rows[0], "bots": bots, "totalNotes": notes}

    def fetch_performances(self) -> list[dict]:
        rows = self.run(
            """
            MATCH (p:Performance {eventId: $eventId})
            CALL (p) {
              MATCH (e:NoteEvent {perfId: p.id, eventId: $eventId})
              WITH e ORDER BY e.seq
              RETURN collect({t: e.t, code: e.noteCode}) AS notes
            }
            RETURN p {
              .id, .name, .isBot, .isGenerated, .archetype, .durationMs, .noteCount,
              .profileTitle, .profileText, .profileTitle_en, .profileText_en, .name_en, .originality,
              .x_full, .y_full, .x_notes, .y_notes, .tribe_full, .tribe_notes,
              .factsJson, .generatedText, .generatedText_en, .emb_full,
              createdAt: toString(p.createdAt)
            } AS p, notes
            ORDER BY p.createdAt
            """
        )
        return [{**r["p"], "notes": r["notes"]} for r in rows if r["notes"]]

    def fetch_tribes(self) -> list[dict]:
        return [r["t"] for r in self.run("MATCH (t:Tribe {eventId: $eventId}) RETURN t {.*} AS t ORDER BY t.mode, t.index")]

    def fetch_similar(self) -> list[dict]:
        return self.run(
            """
            MATCH (a:Performance {eventId: $eventId})-[s:SIMILAR_TO]->(b:Performance {eventId: $eventId})
            RETURN a.id AS source, b.id AS target, s.mode AS mode, s.rank AS rank,
                   s.cosine AS cosine, s.euclidean AS euclidean, s.score AS score,
                   s.explanation AS explanation, s.explanation_en AS explanation_en
            """
        )

    def delete_performances(self, which: Literal["all", "echoes", "people"]) -> int:
        """Deletes this Event's Performances with their notes: all of them, only the Echoes, or only the people."""
        if which not in ("all", "echoes", "people"):
            raise ValueError(which)
        rows = self.run(
            """
            MATCH (p:Performance {eventId: $eventId})
            WHERE $which = 'all' OR ($which = 'echoes' AND p.isBot) OR ($which = 'people' AND NOT p.isBot)
            WITH collect(p.id) AS ids
            CALL (ids) { MATCH (e:NoteEvent {eventId: $eventId}) WHERE e.perfId IN ids DETACH DELETE e }
            CALL (ids) { MATCH (p:Performance {eventId: $eventId}) WHERE p.id IN ids DETACH DELETE p }
            RETURN size(ids) AS n
            """,
            which=which,
        )
        return rows[0]["n"] if rows else 0

    def clear_results(self) -> None:
        """Forgets what the FastPath computed for this Event; the Performances stay."""
        self.run("MATCH (:Performance {eventId: $eventId})-[s:SIMILAR_TO]->() DELETE s")
        self.run("MATCH (t:Tribe {eventId: $eventId}) DETACH DELETE t")
        self.run(
            "MATCH (p:Performance {eventId: $eventId}) REMOVE p.profileTitle, p.profileText, p.profileTitle_en, "
            "p.profileText_en, p.tribe_full, p.tribe_notes, p.x_full, p.y_full, p.x_notes, p.y_notes, "
            "p.originality, p.emb_full, p.emb_notes, p.factsJson"
        )

    def node_id_map(self) -> dict[int, str]:
        """Internal node id -> Performance id, for the engine that reports results by node id (AGA).

        The ONE place this mapping is made. It still uses `id()`: the AGA projection reports those ids,
        and `elementId()` is not what it returns, so do not migrate it.
        """
        rows = self.run("MATCH (p:Performance {eventId: $eventId}) RETURN id(p) AS nodeId, p.id AS id")
        return {r["nodeId"]: r["id"] for r in rows}

    def write_results(self, perf_rows: list[dict], tribes: list[dict], similar: list[dict]) -> None:
        """Replaces this Event's results in ONE transaction: the Stage sees the old results or the new, never half."""

        def work(tx) -> None:
            def step(query: str, **params: Any) -> None:
                if "$eventId" not in query:
                    raise ValueError("an Event query must filter by $eventId")
                tx.run(query, eventId=self.event_id, **params).consume()

            step("MATCH (:Performance {eventId: $eventId})-[s:SIMILAR_TO]->() DELETE s")
            step("MATCH (t:Tribe {eventId: $eventId}) DETACH DELETE t")
            step(
                """
                UNWIND $rows AS r
                MATCH (p:Performance {id: r.id, eventId: $eventId})
                SET p += r.props
                """,
                rows=perf_rows,
            )
            step(
                """
                UNWIND $tribes AS t
                CREATE (tr:Tribe) SET tr = t, tr.eventId = $eventId
                WITH tr, t.memberIds AS members
                REMOVE tr.memberIds
                WITH tr, members
                MATCH (p:Performance {eventId: $eventId}) WHERE p.id IN members
                CREATE (p)-[:IN_TRIBE {mode: tr.mode}]->(tr)
                """,
                tribes=tribes,
            )
            step(
                """
                UNWIND $sims AS s
                MATCH (a:Performance {id: s.source, eventId: $eventId}), (b:Performance {id: s.target, eventId: $eventId})
                CREATE (a)-[:SIMILAR_TO {mode: s.mode, rank: s.rank, cosine: s.cosine, euclidean: s.euclidean, score: s.score}]->(b)
                """,
                sims=similar,
            )

        with driver().session(database=settings.neo4j_database) as session:
            session.execute_write(work)
