"""Mission 48, B-01 and B-16: how knowledge gets in, over the real API, followed to the place where content is made from it (T06, T07, T08; R1.12, R1.13).

Two separate ways: a person hands a file over, or the application reads a feed. For both: every stored step, the approval by another person,
the permission for AI, and what the Central Brain is given. Invented clients, disposable database, no request leaves the machine."""

from __future__ import annotations

import base64
import json
import os

import pytest
from sqlalchemy import text

from brain_nexus.connectors import egress as eg
from brain_nexus.memory.category_knowledge import CategoryKnowledgeAdapter
from brain_nexus.memory.feed_work import FeedWorker
from brain_nexus.sandbox import knowledge_acquisition as KA
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests import m45_files as F

W = S.world("m48in")
A, B = W.clients
ONE, TWO, OTHER = f"{A}-one", f"{A}-two", f"{B}-one"
LA, C = f"/sandbox/v1/clients/{A}/library", "/sandbox/v1/clients"
FACT = "The practice room of Harbour School opens at seven and closes at nine in the evening."
QUESTION = "when does the practice room open"


def _ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


@pytest.fixture(scope="module")
def c(db, settings):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    before = os.environ.get("BN_TEMPORAL_DISPATCH")
    os.environ["BN_TEMPORAL_DISPATCH"] = "queue"  # as on a server: the API stores the job, the core worker does it
    try:
        with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
            S.onboard(client, W)
            yield client
    finally:
        os.environ.pop("BN_TEMPORAL_DISPATCH") if before is None else os.environ.update(BN_TEMPORAL_DISPATCH=before)


def given(db, settings, question=QUESTION, brand=ONE, tenant=A):
    """What the Central Brain gets for a piece of this brand."""
    out = CategoryKnowledgeAdapter(db, settings).context_value(W.p(f"{brand}:editor"), brand, topic=question, keywords=(), objective_text=question)
    return [] if out is None else out["items"]


def feed(c, name, data, who=f"{ONE}:editor", **body):
    return _ok(c.post(LA, headers=W.h(who), json={"filename": name, "content_base64": base64.b64encode(data).decode(), "brand_id": ONE, **body}), 202)


def decide(c, entry, who, decision="approve", version=1):
    return c.post(f"{LA}/{entry}/versions/{version}/review", headers=W.h(who), json={"decision": decision, "note": "read the original"})


def test_a_file_reaches_content_only_after_another_person_approved_it_and_ai_may_read_it(c, db, settings, capsys):
    out = feed(c, "opening hours.pdf", F.pdf(FACT))  # nobody said yet whether AI may read it
    entry, job = out["entry"]["entry_id"], out["job"]["job_id"]
    assert out["job"]["stage"] == "queued" and given(db, settings) == []
    assert FeedWorker(db, settings, isolation="inline").run_once() >= 1
    done = _ok(c.get(f"{LA}/jobs", headers=W.h(f"{A}:admin1"), params={"batch_id": out["job"]["batch_id"]}))["jobs"][0]
    assert [h["stage"] for h in done["history"]] == ["uploaded", "queued", "extracting", "checking", "indexing", "ready"]
    assert given(db, settings) == []  # read, stored, not approved, not allowed for AI

    mine = decide(c, entry, f"{ONE}:editor")
    assert (mine.status_code, mine.json()["error_code"]) == (403, "SELF_APPROVAL")
    _ok(decide(c, entry, f"{A}:admin1"))
    assert given(db, settings) == []  # approved, but nobody said that AI may read it
    _ok(c.post(f"{LA}/ai-use", headers=W.h(f"{A}:admin1"), json={"items": [{"kind": "entry", "id": entry}], "answer": "allowed", "note": "our own text"}))
    hit = given(db, settings)[0]
    assert FACT in hit["content"] and hit["usage"] == "claim_support" and hit["version"] == 1
    assert hit["provenance"]["source_label"] == "opening hours" and hit["provenance"]["permission_basis"] == "client_supplied"

    assert given(db, settings, brand=TWO) == [] and given(db, settings, brand=OTHER, tenant=B) == []  # another brand, another client
    assert c.get(f"{LA}/{entry}", headers=W.h(f"{B}:admin1")).status_code == 403
    _ok(c.post(f"{LA}/{entry}/archive", headers=W.h(f"{A}:admin1"), json={"reason": "the hours changed"}))
    assert given(db, settings) == []
    with capsys.disabled():
        print("\nmanual intake:", json.dumps({"job": job, "entry": entry, "stages": [h["stage"] for h in done["history"]], "extractor": done["stage"],
                                              "given_before": 0, "given_after_approval_and_permission": 1, "given_after_withdrawal": 0}))


def test_what_is_allowed_for_ai_but_not_approved_is_shown_to_people_and_not_used(c, db, settings):
    out = feed(c, "room.txt", b"The quiet room of Harbour School holds twelve people.", ai_use="allowed")
    FeedWorker(db, settings, isolation="inline").run_once()
    assert given(db, settings, "how many people does the quiet room hold") == []
    asked = _ok(c.post("/sandbox/v1/knowledge-playground/tries", headers=W.h(f"{ONE}:editor"),
                       json={"brand_id": ONE, "question": "how many people does the quiet room hold"}))
    assert "twelve" in json.dumps(asked)
    _ok(decide(c, out["entry"]["entry_id"], f"{A}:admin1", "reject"))
    assert given(db, settings, "how many people does the quiet room hold") == []


HOST = "news.example.com"


class Feed:
    calls = 0

    def request(self, **kw):
        self.calls += 1
        return eg.RawResponse(200, {"content-type": "application/xml"}, (
            "<rss><channel><item><title>Harbour School adds a night course</title><link>https://news.example.com/1</link>"
            "<description>Harbour School teaches a night course on risk from March.</description><pubDate>"
            + __import__("email.utils").utils.format_datetime(__import__("datetime").datetime.now(__import__("datetime").timezone.utc)
                                                              - __import__("datetime").timedelta(days=2)) + "</pubDate></item></channel></rss>").encode())


def test_reading_a_feed_is_off_as_shipped_and_lands_in_the_review_queue_when_it_is_on(c, db, settings, capsys, monkeypatch):
    monkeypatch.delenv("BN_CONNECTOR_EGRESS_ENABLED", raising=False)
    nodes = S.seed(c, W)
    _ok(c.post(f"/sandbox/v1/platform/clients/{A}/taxonomy", headers=W.h("padmin1"), json={"node_id": nodes[S.FOREX]["node_id"]}), 201)
    src = _ok(c.post(f"{C}/{A}/knowledge-sources", headers=W.h(f"{A}:admin1"), json={
        "node_id": nodes[S.FOREX]["node_id"], "name": "School news", "collector": "rss", "url": f"https://{HOST}/feed.xml", "ai_use": "allowed",
        "terms_url": f"https://{HOST}/terms", "terms_reviewed": True, "robots_policy": "allowed", "permission_basis": "public_api_terms"}), 201)
    off = _ok(c.post(f"{C}/{A}/knowledge-sources/{src['source_id']}/collect", headers=W.h(f"{A}:admin1"), json={}))
    assert (off["status"], off["error_code"], off["detail"]["network_calls"]) == ("failed", "COLLECTOR_DISABLED", 0)

    way = eg.EgressFetcher({"knowledge_rss": eg.ConnectorEgressPolicy.from_dict("knowledge_rss", {"hosts": [HOST]})}, transport=Feed(),
                           resolver=lambda h, p: ["93.184.216.34"], enabled=True)
    on = KA.KnowledgeAcquisition(db, settings, egress=way).run(W.p(f"{A}:admin1"), "client", A, src["source_id"])
    assert (on["status"], on["new_count"], on["detail"]["network_calls"]) == ("completed", 1, 1)
    with db.scoped(A) as conn:
        item = conn.execute(text("SELECT item_id, review_state, external_ref FROM client_intelligence_items WHERE source_id=:s"), {"s": src["source_id"]}).one()
    assert item[1:] == ("unreviewed", f"https://{HOST}/1")
    _ok(c.post(f"{C}/{A}/brands/{ONE}/knowledge-grants", headers=W.h(f"{A}:admin1"), json={"reason": "may use it"}), 201)
    assert given(db, settings, "night course on risk") == []
    own = c.post(f"{C}/{A}/client-intelligence/{item[0]}/review", headers=W.h(f"{A}:admin1"), json={"decision": "approve"})
    assert (own.status_code, own.json()["error_code"]) == (403, "SELF_APPROVAL")  # who started the reading does not approve what came in
    _ok(c.post(f"{C}/{A}/client-intelligence/{item[0]}/review", headers=W.h(f"{A}:admin2"), json={"decision": "approve"}))
    assert [i["provenance"]["review_state"] for i in given(db, settings, "night course on risk")] == ["approved"]
    with capsys.disabled():
        print("\nautomatic collection:", json.dumps({"as_shipped": {"run": off["run_id"], "code": off["error_code"], "requests": 0},
                                                     "with_the_way_out_open": {"run": on["run_id"], "new": 1, "requests": 1}}))
