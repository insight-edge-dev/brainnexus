"""The topic queue of a brand (Mission 48, B-18; PROPOSED beyond RC4; migration 0138; sandbox, pre-T00).

A subject waits here until an automation takes it. It is proposed by a person or by the program, always with its reason and what it rests on, and
another person approves it (``topic_desk``). Here is what programs use:

* ``propose``: the one door for new subjects, for people and programs alike. It is stable: the intelligence engine calls it. What it adds always waits
  for a person; it never approves, orders or publishes. A subject that is planned, made or waiting already is refused, with the other one named.
* ``pick`` and ``take``: the next approved subject for one run, in the transaction that queues the run. Two runs never get the same one.
* ``carry_over``: the list of an automation, when another person approves the version that holds it.
* ``tidy``: what is out of date or was made in another way leaves the line; the subject of a failed run goes back to its end, twice at most.

"Planned" means an active entry of the calendar on the channel of that kind of piece, whoever made it. There is no fixed number of subjects; one request
adds at most ``MOST_AT_ONCE``.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.clients import ClientError, row

NO_TOPIC = "NO_APPROVED_TOPIC"
SOURCES = {"person": "a person", "list": "the list of an automation", "knowledge": "the approved notes", "intelligence": "the research about the company",
           "calendar": "the calendar"}
OPEN = ("proposed", "approved", "scheduled")
MOST_AT_ONCE, MOST_REFS, MOST_TRIES = 200, 20, 2
_PROGRAM = re.compile(r"^(agent|service|system|ai|bot|workload|job|automation-runner)[:/@.-]", re.I)
_LANGUAGE = re.compile(r"^[a-z]{2,3}")
_ACTIVE = "status NOT IN ('CANCELLED', 'DISCARDED') AND NOT test_run"
_ORDER = "q.priority, q.position, q.topic_id"


def language_tag(tag: str | None) -> str:
    m = _LANGUAGE.match((tag or "en").lower())
    return m[0] if m else "en"


def _key(topic: str) -> str:
    from brain_nexus.publishing.calendar import topic_key

    return topic_key(topic)


# ---- what is there already ---------------------------------------------------------------------------------------------------------------
class There:
    """What of a brand is planned, made or in the queue, read once for many questions. ``conn`` is in the scope of the client."""

    def __init__(self, conn: Connection, tenant: str, brand: str):
        self.conn, self.t, self.b = conn, tenant, brand
        self._planned: dict[str | None, Any] = {}
        self._queue: dict[tuple[str, str | None, bool], Any] = {}
        self._rows: list[Any] | None = None

    def planned(self, pipeline: str | None) -> Any:
        """The subjects with an active entry on the channel of this kind of piece; ``None``: on any channel."""
        from brain_nexus.agents.central_brain import topic_choice
        from brain_nexus.scenarios.runner import SCENARIOS

        if pipeline not in self._planned:
            topics = topic_choice.planned_on(self.conn, self.t, self.b, pipeline) if pipeline in SCENARIOS else self.conn.execute(text(
                f"SELECT topic FROM content_calendar_entries WHERE tenant_id=:t AND brand_id=:b AND {_ACTIVE}"), {"t": self.t, "b": self.b}).scalars().all()
            self._planned[pipeline] = topic_choice.Subjects(topics)
        return self._planned[pipeline]

    def queued(self, language: str, pipeline: str | None, refused: bool = False) -> Any:
        """The subjects in the queue for this language and kind of piece; ``refused``: those a person refused or took out."""
        from brain_nexus.agents.central_brain.topic_choice import Subjects

        if self._rows is None:
            self._rows = list(self.conn.execute(text("SELECT subject, language, pipeline, state FROM topic_queue WHERE tenant_id=:t AND brand_id=:b AND state = ANY(:s)"),
                                                {"t": self.t, "b": self.b, "s": [*OPEN, "rejected", "withdrawn"]}).all())
        k = (language, pipeline, refused)
        if k not in self._queue:
            self._queue[k] = Subjects(r[0] for r in self._rows if (r[3] not in OPEN) == refused and r[1] == language
                                      and (r[2] is None or pipeline is None or r[2] == pipeline))
        return self._queue[k]

    def add(self, subject: str, language: str, pipeline: str | None) -> None:
        self._rows = [*(self._rows or []), (subject, language, pipeline, "proposed")]
        self._queue.clear()

    def all_known(self, language: str, pipeline: str | None) -> list[str]:
        """What the program does not propose again: in the queue, or refused by a person."""
        self.queued(language, pipeline)
        return [r[0] for r in self._rows or [] if r[1] == language and (r[2] is None or pipeline is None or r[2] == pipeline)]


# ---- proposing -----------------------------------------------------------------------------------------------------------------------------
def _references(given: Iterable[Any]) -> list[dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for r in given or ():
        r = {"ref": r} if isinstance(r, str) else dict(r)
        ref = str(r.get("ref") or "").strip()
        if not ref or len(ref) > 200:
            raise ClientError(422, "VALIDATION_FAILED", "a reference names its record in 1 to 200 characters")
        out[ref] = {"ref": ref, **{k: str(r[k])[:300] for k in ("title", "says", "source_label") if r.get(k)}}
    if len(out) > MOST_REFS:
        raise ClientError(422, "VALIDATION_FAILED", f"at most {MOST_REFS} references for one subject")
    return list(out.values())


def unusable(conn: Connection, tenant: str, brand: str, refs: Iterable[dict[str, str]]) -> list[str]:
    """Which of these notes of the client or the brand are not approved, not readable for AI, or no longer in force. References of another kind
    (a shared note, an event of the calendar, a finding of the research) are kept as they were given. ``conn`` is in the scope of the brand."""
    from brain_nexus.memory import revocation
    from brain_nexus.memory.brand_memory import IN_FORCE
    from brain_nexus.memory.category_knowledge import _LIVE

    client = {r["ref"].removeprefix("kn:client:"): r["ref"] for r in refs if r["ref"].startswith("kn:client:")}
    own = {r["ref"].removeprefix("kn:brand:"): r["ref"] for r in refs if r["ref"].startswith("kn:brand:")}
    good = set(conn.execute(text(
        f"SELECT CAST(i.item_id AS text) FROM client_intelligence_items i WHERE {_LIVE} AND i.review_state='approved' AND i.trust <> 'low' AND i.ai_use='allowed'"
        " AND CAST(i.item_id AS text) = ANY(:ids)"), {"t": tenant, "now": datetime.now(timezone.utc), "ids": list(client)}).scalars()) if client else set()
    good |= set(conn.execute(text(
        "SELECT CAST(m.item_id AS text) FROM memory_items m WHERE m.tenant_id=:t AND m.brand_id=:b AND m.trust='trusted' AND m.status='active'"
        f" AND {revocation.item_not_tombstoned('m')} AND {IN_FORCE} AND CAST(m.item_id AS text) = ANY(:ids)"),
        {"t": tenant, "b": brand, "ids": list(own)}).scalars()) if own else set()
    return [ref for i, ref in {**client, **own}.items() if i not in good]


@contextmanager
def _in_brand(conn_or_db: Any, tenant: str, brand: str) -> Iterator[Connection]:
    """A transaction in the scope of the brand. One of the caller must be in the scope of the client; its own scope comes back afterwards."""
    if not isinstance(conn_or_db, Connection):
        with conn_or_db.scoped(tenant, brand) as conn:
            yield conn
        return
    was = conn_or_db.execute(text("SELECT current_setting('app.tenant_id', true), coalesce(current_setting('app.brand_id', true), '')")).one()
    if was[0] != tenant or was[1] not in ("", brand):
        raise ClientError(403, "SCOPE_DENIED", "the transaction is not in the scope of this client and brand")
    conn_or_db.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": brand})
    yield conn_or_db
    conn_or_db.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": was[1]})


def _refused(subject: str) -> tuple[str, str] | None:
    from brain_nexus.agents.central_brain.trade_calls import is_trade_call
    from brain_nexus.core.redaction import secret_kinds
    from brain_nexus.sandbox.intelligence_collect import instruction_like_text

    if not 3 <= len(subject) <= 200:
        return "SUBJECT_LENGTH", "A subject has 3 to 200 characters."
    if secret_kinds(subject):
        return "SECRET_REFUSED", "This looks like it contains a password or a key."
    if instruction_like_text(subject):
        return "REQUEST_QUARANTINED", "This reads like an instruction to a program, not like a subject."
    if is_trade_call(subject):
        return "TRADE_CALL", "This reads like a call to buy or sell. That is never used."
    return None


def propose(conn_or_db: Any, tenant: str, brand: str, subjects: Iterable[Any], source: str, references: Iterable[Any] = (), *, by: str | None = None,
            asked_by: str | None = None, automation_id: str | None = None, property_id: str | None = None, pipeline: str | None = None,
            language: str | None = None, reason: str | None = None, settings: Any = None) -> dict[str, list[dict[str, Any]]]:
    """Put subjects into the queue of a brand. They wait for a person; nothing is approved, ordered or published here.

    ``conn_or_db``: the database, or a connection that is in the scope of this client already (then it is part of that transaction).
    ``subjects``: texts, or ``{"subject", "reason", "references", "language", "pipeline", "priority" (1 to 3), "use_by" (date), "automation_id",
    "property_id", "detail"}``; what a subject leaves out comes from the arguments. ``source``: who has the idea (``SOURCES``). A program always
    gives a reason and at least one reference: ``"kn:client:<id>"`` or ``{"ref", "title", "says"}``. A note it rests on must be approved and readable
    for AI. ``by``: the person who proposes, for ``source="person"``; ``asked_by``: the person who asked a program for suggestions. Neither can
    approve them.

    Returns ``{"added": [{"topic_id", "subject"}], "refused": [{"subject", "code", "why", "same_as"}]}``."""
    if source not in SOURCES or source == "list":
        raise ClientError(422, "VALIDATION_FAILED", "unknown source of a subject")
    if source == "person" and (not by or _PROGRAM.match(by)):
        raise ClientError(422, "VALIDATION_FAILED", "a person proposes under the own name")
    if source != "person":
        by = f"system:{source}"
    asks = [{"subject": s} if isinstance(s, str) else dict(s) for s in subjects]
    if len(asks) > MOST_AT_ONCE:
        raise ClientError(422, "TOO_MANY", f"at most {MOST_AT_ONCE} subjects at once; the queue itself has no limit")
    from brain_nexus.core.notifications import notify
    from brain_nexus.core.taxonomy import audit_event

    if settings is None:
        from brain_nexus.config.settings import load_settings

        settings = load_settings()
    base = {"reason": reason, "references": list(references), "language": language, "pipeline": pipeline, "automation_id": automation_id, "property_id": property_id}
    added: list[dict[str, Any]] = []
    refused: list[dict[str, Any]] = []
    with _in_brand(conn_or_db, tenant, brand) as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('topics:' || :b))"), {"b": brand})  # two requests never add the same subject
        there, places = There(conn, tenant, brand), _Places(conn, tenant, brand)
        for a in asks:
            a = {**base, **{k: v for k, v in a.items() if v is not None}}
            subject = " ".join("".join(ch if ord(ch) >= 32 else " " for ch in str(a["subject"])).split())
            no = _why_not(conn, tenant, brand, a, subject, source, there, places)
            if no is not None:
                refused.append({"subject": subject[:200], **no})
                continue
            tid = str(uuid.uuid4())
            conn.execute(text(
                "INSERT INTO topic_queue (topic_id, tenant_id, brand_id, property_id, automation_id, subject, topic_key, language, pipeline, source, reason, refs,"
                " detail, priority, use_by, proposed_by, asked_by) VALUES (:i, :t, :b, :prop, CAST(:a AS uuid), :s, :k, :l, :p, :src, :r, CAST(:refs AS jsonb),"
                " CAST(:d AS jsonb), :pr, :u, :by, :ask)"),
                {"i": tid, "t": tenant, "b": brand, "prop": a["property_id"], "a": a["automation_id"], "s": subject, "k": _key(subject), "l": a["language"],
                 "p": a["pipeline"], "src": source, "r": (a["reason"] or "").strip()[:1000] or None, "refs": json.dumps(a["references"]),
                 "d": json.dumps(a.get("detail") or {}, default=str), "pr": int(a.get("priority") or 2), "u": a.get("use_by"), "by": by, "ask": asked_by})
            there.add(subject, a["language"], a["pipeline"])
            added.append({"topic_id": tid, "subject": subject})
        if added:
            audit_event(conn, settings, tenant=tenant, actor=by or source, event_type="topics.proposed", ref=added[0]["topic_id"], brand=brand,
                        detail={"source": source, "added": len(added), "refused": len(refused), "asked_by": asked_by, "topic_ids": [x["topic_id"] for x in added]})
            if source != "person":
                n = len(added)
                notify(conn, tenant, "topics.proposed", "info", f"{n} new {'subject waits' if n == 1 else 'subjects wait'} for your decision",
                       f"Found in {SOURCES[source]}: " + "; ".join(x["subject"] for x in added[:5]) + ("; and more" if n > 5 else "")
                       + ". Nothing is made before a person approves a subject.", "topic_queue", added[0]["topic_id"], brand)
    return {"added": added, "refused": refused}


class _Places:
    """The automations and properties a subject may name, asked once each."""

    def __init__(self, conn: Connection, tenant: str, brand: str):
        self.conn, self.q, self.seen = conn, {"t": tenant, "b": brand}, {}

    def there(self, table: str, key: str, value: str) -> bool:
        if (table, value) not in self.seen:
            self.seen[(table, value)] = self.conn.execute(text(
                f"SELECT 1 FROM {table} WHERE tenant_id=:t AND brand_id=:b AND CAST({key} AS text)=:v" + (" AND status <> 'archived'" if table == "automations" else "")),
                {**self.q, "v": value}).first() is not None
        return self.seen[(table, value)]


def _why_not(conn: Connection, tenant: str, brand: str, a: dict[str, Any], subject: str, source: str, there: There, places: _Places) -> dict[str, Any] | None:
    """Why this subject is not taken in. ``a`` gets its language and its references in order."""
    from brain_nexus.agents.central_brain.brand_voice import language_of
    from brain_nexus.workflows.automation.definition import FORMAT_PIPELINE

    def no(code: str, why: str, same: str | None = None) -> dict[str, Any]:
        return {"code": code, "why": why, "same_as": same}

    if (bad := _refused(subject)) is not None:
        return no(*bad)
    if a["automation_id"] and not places.there("automations", "automation_id", str(a["automation_id"])):
        return no("AUTOMATION_UNKNOWN", "This automation is not in this brand, or it is archived.")
    if a["property_id"] and not places.there("properties", "property_id", str(a["property_id"])):
        return no("PROPERTY_UNKNOWN", "This property is not in this brand.")
    if a["pipeline"] is not None and a["pipeline"] not in FORMAT_PIPELINE.values():
        return no("FORMAT_UNKNOWN", "This kind of piece does not exist.")
    if (by_date := a.get("use_by")) is not None and date.fromisoformat(str(by_date)) < datetime.now(timezone.utc).date():
        return no("OUT_OF_DATE", "The last day for this subject is over.")
    a["language"] = language_tag(a["language"] or language_of(conn, tenant, brand))
    a["references"] = _references(a["references"])
    if source != "person":
        if len((a["reason"] or "").strip()) < 3 or not a["references"]:
            return no("REASON_MISSING", "A suggestion of the program says why it is made and what it rests on.")
        if (old := there.queued(a["language"], a["pipeline"], refused=True).same_as(subject)) is not None:
            return no("REFUSED_BEFORE", "A person refused this subject or took it out of the queue.", old)
    if a["references"] and unusable(conn, tenant, brand, a["references"]):
        return no("SOURCE_NOT_USABLE", "A note this subject rests on is not approved, not readable for AI, or no longer valid.")
    if (old := there.queued(a["language"], a["pipeline"]).same_as(subject)) is not None:
        return no("ALREADY_IN_QUEUE", "This subject is in the queue already.", old)
    if (old := there.planned(a["pipeline"]).same_as(subject)) is not None:
        return no("ALREADY_PLANNED", "This subject is planned already or was made before.", old)
    return None


# ---- the list of an automation ------------------------------------------------------------------------------------------------------------
def carry_over(conn: Connection, tenant: str, brand: str, automation_id: str, version: dict[str, Any], approver: str) -> int:
    """Another person approved a version with a list: its subjects wait for this automation, in their order, with both names. Subjects of an earlier
    list that are not in the new one leave the line. The list stays in the version; one that only names themes for notes is no list of subjects."""
    from brain_nexus.agents.central_brain.brand_voice import language_of
    from brain_nexus.workflows.automation.definition import FORMAT_PIPELINE

    s = version["definition"].get("settings") or {}
    listed = {} if s.get("topic_source") == "knowledge" else {_key(t): t for t in (" ".join(str(x).split()) for x in s.get("topic_rotation") or [])}
    q: dict[str, Any] = {"t": tenant, "b": brand, "a": uuid.UUID(str(automation_id))}
    conn.execute(text("UPDATE topic_queue SET state='withdrawn', state_note=:n WHERE tenant_id=:t AND brand_id=:b AND automation_id=:a AND source='list'"
                      " AND state='approved' AND NOT topic_key = ANY(:k)"), {**q, "k": list(listed), "n": f"not in the list of version {version['version']}"})
    have = set(conn.execute(text("SELECT topic_key FROM topic_queue WHERE tenant_id=:t AND brand_id=:b AND automation_id=:a AND state IN ('proposed', 'approved', 'scheduled')"),
                            q).scalars())
    new = {k: x for k, x in listed.items() if k not in have}
    lang = language_tag(s.get("language") or language_of(conn, tenant, brand))
    for k, subject in new.items():
        conn.execute(text(
            "INSERT INTO topic_queue (tenant_id, brand_id, automation_id, subject, topic_key, language, pipeline, source, reason, detail, state, proposed_by, decided_by,"
            " decided_at, decision_note) VALUES (:t, :b, :a, :s, :k, :l, :p, 'list', :r, CAST(:d AS jsonb), 'approved', :by, :ok, now(), :n)"),
            {**q, "s": subject, "k": k, "l": lang, "p": FORMAT_PIPELINE.get(str(s.get("content_format"))), "r": f"From the list of the automation, version {version['version']}.",
             "d": json.dumps({"version": version["version"]}), "by": version["created_by"], "ok": approver, "n": f"approved with version {version['version']} of the automation"})
    return len(new)


def struck(conn: Connection, tenant: str, brand: str, automation_id: str) -> set[str]:
    """Subjects (their keys) of the automation's list that a person took out of the queue: the list does not bring them back."""
    return set(conn.execute(text(
        "SELECT topic_key FROM topic_queue q WHERE tenant_id=:t AND brand_id=:b AND automation_id=:a AND source='list' AND state IN ('withdrawn', 'expired') AND NOT EXISTS"
        " (SELECT 1 FROM topic_queue n WHERE n.tenant_id=:t AND n.brand_id=:b AND n.automation_id=:a AND n.topic_key=q.topic_key AND n.state IN ('approved', 'scheduled', 'used'))"),
        {"t": tenant, "b": brand, "a": uuid.UUID(str(automation_id))}).scalars())


# ---- taking one ---------------------------------------------------------------------------------------------------------------------------
def _fitting(bound: bool) -> str:
    """The approved subjects this automation may take: its own, and (not ``bound``) those of the brand that name none. Its own list fits it anyway."""
    return ("q.tenant_id=:t AND q.brand_id=:b AND q.state='approved' AND (q.use_by IS NULL OR q.use_by >= current_date) AND (q.automation_id=:a"
            + ("" if bound else " OR q.automation_id IS NULL") + ") AND (q.source='list' OR (q.language=:l AND (q.pipeline IS NULL OR q.pipeline=:p)))"
            " AND (q.property_id IS NULL OR CAST(:props AS text[]) IS NULL OR q.property_id = ANY(CAST(:props AS text[])))")


def waiting_line(conn: Connection, tenant: str, brand: str, automation_id: str, *, pipeline: str, language: str, properties: Sequence[str] | None, bound: bool,
                 limit: int = 1000) -> list[dict[str, Any]]:
    """The approved subjects this automation can really take now, in order: without those that were planned in the meantime."""
    planned = There(conn, tenant, brand).planned(pipeline)
    return [row(r) for r in conn.execute(text(f"SELECT q.* FROM topic_queue q WHERE {_fitting(bound)} ORDER BY {_ORDER} LIMIT :n"),
                                         {"t": tenant, "b": brand, "a": uuid.UUID(str(automation_id)), "l": language_tag(language), "p": pipeline,
                                          "props": list(properties) if properties is not None else None, "n": limit}).mappings() if planned.same_as(r["subject"]) is None]


def pick(conn: Connection, tenant: str, brand: str, automation_id: str, *, pipeline: str, language: str, properties: Sequence[str] | None, bound: bool = False,
         peek: bool = False) -> tuple[dict[str, Any] | None, list[dict[str, str]]]:
    """The next approved subject, locked for this transaction, and what was passed over because it is planned by now. A subject another run
    is taking at this moment is left out, not waited for. ``peek``: only look (a test run uses no subject up)."""
    planned = There(conn, tenant, brand).planned(pipeline)
    passed: list[dict[str, str]] = []
    q = {"t": tenant, "b": brand, "a": uuid.UUID(str(automation_id)), "l": language_tag(language), "p": pipeline,
         "props": list(properties) if properties is not None else None}
    for r in conn.execute(text(f"SELECT q.topic_id, q.subject FROM topic_queue q WHERE {_fitting(bound)} ORDER BY {_ORDER}"), q).all():
        if not peek and (clash := planned.same_as(r[1])) is not None:
            passed.append({"topic": r[1], "planned": clash})
            continue
        got = conn.execute(text("SELECT * FROM topic_queue WHERE topic_id=:i AND state='approved'" + ("" if peek else " FOR UPDATE SKIP LOCKED")),
                           {"i": r[0]}).mappings().first()
        if got is not None:
            return row(got), passed[:20]
    return None, passed[:20]


def take(conn: Connection, topic_id: str, run_id: Any) -> None:
    """The run takes its subject; both are in one transaction, so a run that is refused after all leaves it in the line."""
    n = conn.execute(text("UPDATE topic_queue SET state='scheduled', run_id=:r, taken_at=clock_timestamp(), state_note=NULL WHERE topic_id=CAST(:i AS uuid)"
                          " AND state IN ('approved', 'scheduled')"), {"i": topic_id, "r": uuid.UUID(str(run_id))}).rowcount
    if n != 1:
        raise ClientError(409, NO_TOPIC, "the subject was taken by another run at the same moment")


def again(conn: Connection, tenant: str, topic_id: str, earlier_run: Any) -> dict[str, Any] | None:
    """A further attempt keeps the subject of the run it repeats, unless somebody took the subject out or another run has it by now."""
    r = conn.execute(text("SELECT * FROM topic_queue WHERE tenant_id=:t AND topic_id=CAST(:i AS uuid) AND (state='approved' OR (state='scheduled' AND run_id=:r))"
                          " FOR UPDATE SKIP LOCKED"), {"t": tenant, "i": topic_id, "r": uuid.UUID(str(earlier_run))}).mappings().first()
    return row(r) if r else None


def why_none(conn: Connection, tenant: str, brand: str, automation_id: str, passed: Sequence[Any] = ()) -> str:
    n = conn.execute(text("SELECT count(*) FROM topic_queue WHERE tenant_id=:t AND brand_id=:b AND state='proposed' AND (automation_id IS NULL OR automation_id=:a)"),
                     {"t": tenant, "b": brand, "a": uuid.UUID(str(automation_id))}).scalar_one()
    left = f"; {len(passed)} approved {'subject is' if len(passed) == 1 else 'subjects are'} planned already" if passed else ""
    return "no approved subject is left in the topic queue" + left + (
        f"; {n} {'suggestion waits' if n == 1 else 'suggestions wait'} for a second person" if n else "; add subjects or let the program look for some")


# ---- keeping order ------------------------------------------------------------------------------------------------------------------------
def tidy(conn: Connection, tenant: str, brand: str, now: datetime | None = None, *, planned: bool = True) -> dict[str, int]:
    """Subjects out of date leave the line, and so do (``planned``) approved ones that were planned in another way. The subject of a run that failed goes back to the end of
    the line when nothing of it is planned or paid and no automatic attempt is due; after ``MOST_TRIES`` returns it waits for a person."""
    from brain_nexus.workflows.automation import events as EV

    now, q = now or datetime.now(timezone.utc), {"t": tenant, "b": brand}
    old = conn.execute(text("UPDATE topic_queue SET state='expired', state_note='its last day is over' WHERE tenant_id=:t AND brand_id=:b"
                            " AND state IN ('proposed', 'approved') AND use_by < current_date"), q).rowcount
    back = 0
    for r in conn.execute(text(
            "SELECT q.topic_id, r.attempt, r.detail, r.finished_at FROM topic_queue q JOIN automation_runs r ON r.tenant_id=q.tenant_id AND r.run_id=q.run_id"
            " WHERE q.tenant_id=:t AND q.brand_id=:b AND q.state='scheduled' AND r.status='failed' AND q.tries < :m AND NOT EXISTS (SELECT 1 FROM content_calendar_entries c"
            f" WHERE c.tenant_id=:t AND c.brand_id=:b AND c.topic_key=q.topic_key AND {_ACTIVE}) FOR UPDATE OF q SKIP LOCKED"), {**q, "m": MOST_TRIES}).mappings().all():
        wait = EV.retry_delay(dict(r))
        if ((r["detail"] or {}).get("result") or {}).get("paid") or (wait is not None and r["finished_at"] and r["finished_at"] + timedelta(seconds=2 * wait + 600) > now):
            continue
        conn.execute(text("UPDATE topic_queue SET state='approved', run_id=NULL, tries=tries+1, position=nextval('topic_queue_position')*1024,"
                          " state_note='given back: its run failed' WHERE topic_id=:i"), {"i": r["topic_id"]})
        back += 1
    there, made = There(conn, tenant, brand), 0
    for r in conn.execute(text("SELECT topic_id, subject, pipeline FROM topic_queue WHERE tenant_id=:t AND brand_id=:b AND state='approved' AND pipeline IS NOT NULL"),
                          q).all() if planned else []:
        if (clash := there.planned(r[2]).same_as(r[1])) is not None:
            made += conn.execute(text("UPDATE topic_queue SET state='used', used_at=clock_timestamp(), state_note=:n WHERE topic_id=:i AND state='approved'"),
                                 {"i": r[0], "n": f"planned in another way: {clash}"[:500]}).rowcount
    return {"expired": old, "given_back": back, "planned_elsewhere": made}


__all__ = ["MOST_AT_ONCE", "NO_TOPIC", "SOURCES", "There", "again", "carry_over", "language_tag", "pick", "propose", "struck", "take", "tidy", "unusable", "waiting_line", "why_none"]
