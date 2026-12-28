"""Mission 45 (TR04-06): a breaking subject takes the same way as every other one, through every check to the decision of a second
person; and work about the same subject on two channels ends with one owner, or with two and a stated reason. Uses the world of
``test_m45_piece_control``: throwaway database, stand-in providers, nothing published."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

from sqlalchemy import text

from brain_nexus.agents.central_brain import breaking_subject
from brain_nexus.agents.central_brain.category_knowledge import with_category_knowledge
from brain_nexus.agents.central_brain.contracts import ContextItem
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError
from brain_nexus.core.contracts import Scope
from brain_nexus.core.work_people import Assignments
from brain_nexus.memory.brand_memory import BrandMemory
from brain_nexus.tests import test_m45_piece_control as P
from brain_nexus.tests.conftest import T1

c = P.c
H, ok, refused, make, item, approve, A = P.H, P.ok, P.refused, P.make, P.item, P.approve, P.A
# worded as a plain report: beside a sentence about an exchange only such words may stand (``trade_calls``)
NEWS = "Exchange opens an hour later from March"
KNOWN = (("New opening hour of the exchange", "The exchange opens an hour later from March because the clocks change in its country."),
         ("What moves with the hour", "When the exchange opens an hour later, the first and the last hour of its day move as well."),
         ("What to check", "Before March, look up the opening hour of the exchange in the time of your own country."))
RAVI, MEERA = "m45p-editor", "m45p-second"
AUTHOR = Principal(actor_id="m45p-author", roles=frozenset({"publisher", "brand_editor"}), human=True,
                   scope=Scope(tenant_id=T1, brand_id=P.BA, property_id=None))


def ts(hours: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def seen(c, mark, places=("exchange", "regulator"), **over):
    """What a person of the team observed: a report that is current for one day."""
    src = [{"source_id": f"{mark}-{x}", "category": "manual_research", "connector_id": "manual_import", "method": "manual_upload",
            "authorization": "owner_export", "authorization_ref": f"Announced on the website of the {x}",
            "ai_use": "allowed"} for x in places]
    return ok(c.post("/sandbox/v1/research/signals", headers=H("author"), json={
        "brand_id": P.BA, "trigger": "manual_observation", "sources": src, "signals": [{
            "signal_id": mark, "source_id": src[0]["source_id"], "kind": "news_event", "topic": NEWS, "claim": "The new opening hours were announced",
            "observed_at": ts(-1), "expires_at": ts(23), "risk": "low", "urgency": "high", "synthetic": False,
            "evidence": [{"evidence_ref": s["authorization_ref"], "source_id": s["source_id"], "stance": "supports", "synthetic": False}
                         for s in src], **over}]}), 202)


def test_hurry_replaces_no_second_source_and_no_agreement_between_them(c):
    one = seen(c, "tr0406-one", places=("exchange",))
    assert (one["status"], one["failure_code"], one["approval_id"]) == ("HELD", "PENDING_EVIDENCE", None)
    against = seen(c, "tr0406-against", evidence=[
        {"evidence_ref": "Announced on the website of the exchange", "source_id": "tr0406-against-exchange", "stance": "supports", "synthetic": False},
        {"evidence_ref": "Announced on the website of the regulator", "source_id": "tr0406-against-regulator", "stance": "contradicts", "synthetic": False}])
    assert (against["status"], against["failure_code"], against["approval_id"]) == ("HELD", "CONFLICTING_EVIDENCE", None)
    call = seen(c, "tr0406-call", topic="Buy gold now before the news")  # two sources that agree do not make it allowed
    assert (call["status"], call["failure_code"], call["approval_id"]) == ("HELD", "TRADE_CALL_REFUSED", None)


def test_a_breaking_subject_goes_through_every_check_to_the_decision_of_a_second_person(c, db):
    got = seen(c, "tr0406-news")
    assert got["status"] == "AWAITING_APPROVAL" and got["published"] is False, got
    with db.scoped(T1) as conn:
        chance, = conn.execute(text("SELECT result->'opportunities' FROM brain_executions WHERE execution_id = CAST(:e AS uuid)"),
                               {"e": got["execution_id"]}).scalar_one()
        sha = conn.execute(text("SELECT asset_sha256 FROM approvals WHERE approval_id = CAST(:a AS uuid)"), {"a": got["approval_id"]}).scalar_one()
    assert (chance["stream"], chance["urgency"], chance["topic"], chance["auto_publish"]) == ("breaking_trends", "high", NEWS, False)
    # already whether it is used at all is decided by somebody else than the person who saw it
    url, body = f"/sandbox/v1/approvals/{got['approval_id']}/decision", {"decision": "approve", "asset_hash": sha}
    assert c.post(url, headers=H("author"), json=body).status_code in (403, 409)
    ok(c.post(url, headers=H("approver"), json=body))

    # hurry writes nothing the brand has no approved knowledge about: the piece is held and says so
    early = ok(c.post("/sandbox/v1/production/runs", headers=H("author"), json={
        "brand_id": P.BA, "property_id": P.PA, "pipeline": "whatsapp", "topic": chance["topic"],
        "planned_date": (date.today() + timedelta(days=330)).isoformat()}), 202)
    with db.scoped(T1, P.BA) as conn:  # what was taken for knowledge about it, should this ever fail
        used = [tuple(r) for r in conn.execute(text("SELECT DISTINCT item_ref, title, source_label FROM knowledge_references WHERE execution_id::text = :e"), {"e": early["run_id"]})]
    assert early["run_status"] == "COMPLETED_WITH_HOLDS", (used, [(s["key"], s["status"], s["reason"]) for s in early["stages"]])
    assert any("no approved knowledge about this subject" in s["reason"] for s in early["stages"])
    assert item(c, f"pr-{early['run_id']}")["status"] != "awaiting_approval"
    for title, content in KNOWN:
        BrandMemory(db).add_knowledge(AUTHOR, P.BA, kind="knowledge", title=title, content=content, source_ref="exchange.pdf")

    news = f"pr-{early['run_id']}"  # the same piece again: a second one about the same subject is refused while this one is open
    again = ok(c.post(f"{P.I}/{news}/regenerate", headers=H("author"), json={"expected_version": 1}))["production_run_id"]
    calm = make(c, 431, "How an exchange decides its opening hours")

    def stages(run):
        v = ok(c.get(f"/sandbox/v1/production/runs/{run}", headers=H("author")))
        assert v["run_status"] == "AWAITING_APPROVAL", [(s["key"], s["status"], s["reason"]) for s in v["stages"]]
        return {s["key"]: s["status"] for s in v["stages"]}

    slow, fast = stages(calm.removeprefix("pr-")), stages(again)
    known = {"brand_memory", "evidence_matching"}  # what the brand knows about a subject differs; that it was looked at does not
    assert list(fast) == list(slow) and {k: v for k, v in fast.items() if k not in known} == {k: v for k, v in slow.items() if k not in known}
    assert all(fast[k] not in ("PENDING", "NOT_APPLICABLE") for k in (*known, "claim_extraction", "compliance", "evaluation", "approval")), fast
    now = item(c, news)
    assert now["status"] == "awaiting_approval"
    refused(approve(c, now, asset_hash="0" * 64), 409, "ASSET_HASH_MISMATCH")
    assert approve(c, now, who="author").status_code in (403, 409)  # not the person who made it, also when it is urgent
    assert ok(approve(c, now))["item"]["status"] == "approved"


OFFICE = (("Summer opening hours of the office", "In summer the office in the old town opens later and closes later on each day of the week."),
          ("Who answers in summer", "During the summer opening hours the office answers calls until it closes."),
          ("Where the summer hours are shown", "The new opening hours of the office in summer hang at its door in the old town."))
SHORT, LONG = "Office opening hours in summer", "The office in the old town has new opening hours in summer and closes later"


def approved(c, db, mark, topic, claim):
    got = seen(c, mark, places=("town", "newspaper"), topic=topic, claim=claim)  # a source named "exchange" has the words read as a market report
    assert got["status"] == "AWAITING_APPROVAL", got
    with db.scoped(T1) as conn:
        sha = conn.execute(text("SELECT asset_sha256 FROM approvals WHERE approval_id = CAST(:a AS uuid)"), {"a": got["approval_id"]}).scalar_one()
    ok(c.post(f"/sandbox/v1/approvals/{got['approval_id']}/decision", headers=H("approver"), json={"decision": "approve", "asset_hash": sha}))
    return got["execution_id"]


def test_how_long_the_news_is_does_not_decide_whether_the_brand_knows_something_about_it(c, db):
    """An order names its category at its end. Whether that word is still among the first words of the order must not matter."""
    claim = "The office announced its hours for the summer"
    for n, topic in enumerate((SHORT, LONG)):
        approved(c, db, f"tr0406-office-{n}", topic, claim)
    channel = next(x["channel_id"] for x in ok(c.get("/sandbox/v1/channels", headers=H("author")))["items"]
                   if x["brand_id"] == P.BA and x["platform"] == "whatsapp")

    def draft(topic):
        v = ok(c.post("/sandbox/v1/brain/executions", headers=H("author"), json={
            "objective": f"Topic: {topic}\n\nCreate educational whatsapp content explaining {topic}. Angle: the basics. Category: forex.",
            "brand_id": P.BA, "property_id": P.PA, "platform": "whatsapp", "channel_id": channel, "format": "text"}), 202)
        with db.scoped(T1, P.BA) as conn:
            row = conn.execute(text("SELECT status, failure, context, normalized FROM brain_executions WHERE execution_id = CAST(:e AS uuid)"),
                               {"e": v["execution_id"]}).mappings().one()
        known = next(i for i in row["context"]["items"] if i["key"] == "topic_knowledge")["value"] or []
        return row, "forex" in row["normalized"]["keywords"], [k["title"] for k in known]

    (short, inside, none), (long, outside, nothing) = draft(SHORT), draft(LONG)
    assert (inside, none, nothing) == (True, [], [])
    assert outside is False  # the two really differ in what decided before
    for row in (short, long):
        assert row["status"] == "HELD", (row["status"], row["failure"])
    _, _, usual = draft("How an office decides its opening hours")  # no news: the notes of the category count as before
    assert "Stop-loss orders" in usual

    for title, content in OFFICE:
        BrandMemory(db).add_knowledge(AUTHOR, P.BA, kind="knowledge", title=title, content=content, source_ref="office.pdf")
    for topic in (SHORT, LONG):
        row, _, known = draft(topic)
        assert row["status"] == "AWAITING_APPROVAL", (row["status"], row["failure"], known)
        assert known and set(known) <= {t for t, _ in OFFICE}, known


def test_a_piece_made_from_the_news_has_its_approved_statement_and_another_client_no_news(c, db):
    topic, claim = "A new door for the reading room", "The reading room has a new door on its garden side"
    run_id = approved(c, db, "tr0406-door", topic, claim)
    made = ok(c.post("/sandbox/v1/production/runs", headers=H("author"), json={
        "brand_id": P.BA, "property_id": P.PA, "pipeline": "whatsapp", "topic": topic, "text_only": True,
        "from_signal": {"run_id": run_id, "signal_id": "tr0406-door"}, "planned_date": (date.today() + timedelta(days=332)).isoformat()}), 202)
    assert not any("no approved knowledge about this subject" in str(s["reason"]) for s in made["stages"]), made["stages"]
    with db.scoped(T1, P.BA) as conn:
        ctx = conn.execute(text("SELECT context FROM brain_executions WHERE correlation_id LIKE :c AND spec_workflow_id = 'W06'"),
                           {"c": f"prod-{made['run_id'][:8]}-%"}).scalars().first()
    known = next(i for i in ctx["items"] if i["key"] == "topic_knowledge")["value"]
    assert [(k["item_id"], k["content"]) for k in known] == [(f"signal:{run_id}:tr0406-door", claim)]
    assert breaking_subject.look(db, T1, P.BA, topic.upper() + ".") is not None
    assert breaking_subject.look(db, P.T2, P.BB, topic) is None and breaking_subject.look(db, T1, P.BA, "A new door") is None


def test_knowledge_of_the_industry_stands_beside_a_note_about_the_news_and_never_for_it():
    def item(key, value):
        return ContextItem(key=key, status="AVAILABLE" if value else "MISSING", value=value, source="test", trust="trusted")

    entry = {"item_ref": "kn:shared:1", "level": "shared", "title": "Offices", "content": "An office keeps its opening hours at its door.",
             "usage": "claim_support", "distance": 0.1, "provenance": {"source_label": "industry"}}
    note = {"item_id": "n1", "title": OFFICE[0][0], "content": OFFICE[0][1], "kind": "knowledge", "tags": [], "source_ref": "office.pdf", "version": 1}

    def known(own, news):
        items = (item("topic_knowledge", own), item("category_knowledge", {"items": [entry]}), *([item(breaking_subject.KEY, {"topic": SHORT})] if news else []))
        ctx = with_category_knowledge(SimpleNamespace(
            items=items, get=lambda k: next((i for i in items if i.key == k), None),
            model_copy=lambda update: SimpleNamespace(get=lambda k: next((i for i in update["items"] if i.key == k), None))))
        return [k["item_id"] for k in ctx.get("topic_knowledge").value or []]

    assert known(None, True) == [] and known([note], True) == ["n1", "kn:shared:1"] and known(None, False) == ["kn:shared:1"]
    chunk = {"usage": "claim_support", "title": None}
    ev = breaking_subject.own_evidence({"claim_support_ids": ["a", "b"], "items": [
        {**chunk, "chunk_id": "a", "content": OFFICE[2][1]}, {**chunk, "chunk_id": "b", "content": "A stop-loss order closes a position."},
        {"usage": "context_only", "chunk_id": "c", "content": "Something else."}]}, SHORT)
    assert ev["claim_support_ids"] == ["a"] and [i["chunk_id"] for i in ev["items"]] == ["a", "c"]


def give(c, ref, to, who="author", **over):
    cur = ok(c.get(A, headers=H("author"), params={"kind": "hold", "ref": ref}))["current"]
    return c.post(A, headers=H(who), json={"kind": "hold", "ref": ref, "assignee": to, "replaces": cur and cur["assignment_id"], **over})


def holder(c, ref):
    cur = ok(c.get(A, headers=H("author"), params={"kind": "hold", "ref": ref}))["current"]
    return cur and cur["assignee"]


def test_the_same_subject_on_two_channels_ends_with_one_owner(c, db, settings):
    subject = "Rollover costs over a long weekend"
    message, other = make(c, 433, subject), make(c, 434, "What a trading journal is for")
    run = ok(c.post("/sandbox/v1/production/runs", headers=H("author"), json={
        "brand_id": P.BA, "property_id": P.PA, "pipeline": "shorts", "topic": subject,
        "planned_date": (date.today() + timedelta(days=435)).isoformat()}), 202)
    film = f"pr-{run['run_id']}"
    assert {item(c, message)["platform"], item(c, film)["platform"]} == {"whatsapp", "youtube"}
    due = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    first = ok(give(c, message, RAVI, due_at=due))["current"]
    ok(give(c, other, MEERA))  # another subject is nobody's double

    no = give(c, film, MEERA)
    refused(no, 409, "SAME_SUBJECT")
    double, = no.json()["details"]["others"]
    assert (double["ref"], double["subject"], double["assignee"], double["assignee_name"]) == (message, subject, RAVI, "Ravi")
    assert ok(c.get(A, headers=H("author"), params={"kind": "hold", "ref": film}))["same_subject"] == [double]  # the page says it before
    refused(give(c, film, MEERA, same="together", others=[]), 409, "SAME_SUBJECT")  # a page that did not show it
    refused(give(c, film, MEERA, same="separate", others=[first["assignment_id"]], note="no"), 422, "REASON_REQUIRED")
    assert (holder(c, film), holder(c, message)) == (None, RAVI)  # nothing was given by any of these

    ok(give(c, film, MEERA, same="together", others=[first["assignment_id"]], note="one person writes about it"))
    moved = ok(c.get(A, headers=H("author"), params={"kind": "hold", "ref": message}))
    assert holder(c, film) == moved["current"]["assignee"] == MEERA and moved["current"]["due_at"] == first["due_at"]
    assert (moved["history"][0]["assignee"], moved["history"][0]["outcome"]) == (RAVI, "reassigned")
    assert {message, film, other} <= {x["ref"] for x in ok(c.get(f"{A}/mine", headers=H("second")))["items"]}

    # two people only with a reason, which stays with the work
    mine = ok(c.get(A, headers=H("author"), params={"kind": "hold", "ref": film}))["current"]["assignment_id"]
    why = "the film explains it to beginners, the message is for clients"
    ok(give(c, message, RAVI, same="separate", others=[mine], note=why))
    now = ok(c.get(A, headers=H("author"), params={"kind": "hold", "ref": message}))["current"]
    assert (now["assignee"], now["note"], holder(c, film)) == (RAVI, why, MEERA)

    # two members of the team at the same moment: one of them gets it, the other one is told
    for ref, who in ((message, "editor"), (film, "second")):
        aid = ok(c.get(A, headers=H("author"), params={"kind": "hold", "ref": ref}))["current"]["assignment_id"]
        ok(c.post(f"{A}/answer", headers=H(who), json={"kind": "hold", "ref": ref, "assignment_id": aid, "answer": "done", "reason": "written"}))

    def at_once(x):
        try:
            Assignments(db, settings).assign(AUTHOR, "hold", x[0], assignee=x[1], due_at=None, note=None, replaces=None)
            return "given"
        except ClientError as e:
            return e.code

    with ThreadPoolExecutor(2) as ex:
        assert sorted(ex.map(at_once, ((message, RAVI), (film, MEERA)))) == ["SAME_SUBJECT", "given"]


def test_a_piece_is_found_as_soon_as_it_is_made_and_only_by_its_own_client(c, db):
    """Opened by a link right after it was made, before anybody read a list of pieces."""
    ok(c.get("/sandbox/v1/content/items", headers=H("author")))
    new = make(c, 436, "Why a rate decision moves a currency")

    def rows():
        with db.scoped(T1) as conn:
            return conn.execute(text("SELECT (SELECT count(*) FROM content_index WHERE tenant_id=:t AND content_id=:c), (SELECT count(*) FROM"
                                     " content_index_dirty WHERE tenant_id=:t AND ref=:r)"), {"t": T1, "c": new, "r": new.removeprefix("pr-")}).one()

    before = rows()
    assert before[0] == 0 and before[1] > 0
    q = {"kind": "hold", "ref": new}
    assert c.get(A, headers=H("other"), params=q).status_code == 404 and rows() == before  # another client neither finds nor adds it
    assert ok(c.get(A, headers=H("author"), params=q))["current"] is None
    assert rows() == (1, before[1])  # its own row; the note of what changed stays for the list
    assert c.get(A, headers=H("author"), params={**q, "ref": f"pr-{uuid.uuid4()}"}).status_code == 404
    assert c.get(A, headers=H("author"), params={**q, "ref": "no piece"}).status_code == 404
    assert ok(give(c, new, RAVI))["current"]["assignee"] == RAVI


def test_another_client_learns_nothing_of_it(c):
    held = ok(c.get("/sandbox/v1/content/items", headers=H("author")))["items"][0]["content_id"]
    q = {"kind": "hold", "ref": held}
    assert c.get(A, headers=H("other"), params=q).status_code == 404 and c.get(A, headers=H("viewer"), params=q).status_code == 403
