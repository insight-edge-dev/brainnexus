"""May AI read this source (TR15-01; throwaway database, synthetic texts): what nobody answered is held back from every way to AI, a person with
the right to say so answers it in one place, and the answer holds at once for everything that came from the source."""

from __future__ import annotations

import json
import os
import uuid

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain import intelligence_hub as hub
from brain_nexus.agents.central_brain import role_context
from brain_nexus.core import ai_use
from brain_nexus.core.clients import ClientError
from brain_nexus.memory import semantic
from brain_nexus.memory.feed_work import FeedWorker
from brain_nexus.memory.find import find_knowledge
from brain_nexus.memory.intelligence import MemoryIntelligence
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests.conftest import principal

W = S.world("m45ai")
A, B = W.clients
ONE, TWO = f"{A}-one", f"{A}-two"
P, C, IH = "/sandbox/v1/platform", "/sandbox/v1/clients", "/sandbox/v1/intelligence"
LA, LP = f"{C}/{A}/library", f"{P}/library"
NOTE = "the contract of March allows it"


def _ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


def _err(r, status, code):
    assert (r.status_code, r.json().get("error_code")) == (status, code), r.text


@pytest.fixture(scope="module")
def c(db, settings):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    before = os.environ.get("BN_TEMPORAL_DISPATCH")
    os.environ["BN_TEMPORAL_DISPATCH"] = "queue"
    try:
        with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
            S.onboard(client, W)
            node = S.seed(client, W)[S.SOURDOUGH]["node_id"]
            root = S.nodes_by_path(client, W)[S.BAKING]["node_id"]
            _ok(client.post(f"{P}/clients/{A}/taxonomy", headers=W.h("padmin1"), json={"node_id": root}), 201)
            _ok(client.put(f"{C}/{A}/brands/{ONE}/niches", headers=W.h(f"{A}:admin1"), json={"node_ids": [node], "primary_node_id": node}))
            _ok(client.post(f"{C}/{A}/brands/{ONE}/knowledge-grants", headers=W.h(f"{A}:admin1"), json={"node_id": node, "reason": "may use it"}), 201)
            client.node = node
            yield client
    finally:
        os.environ.pop("BN_TEMPORAL_DISPATCH") if before is None else os.environ.update(BN_TEMPORAL_DISPATCH=before)


def _find(db, settings, question):
    p = principal(actor=f"{A}-reader", roles=("brand_editor",), tenant=A, brand=ONE, prop=None, human=True)
    return find_knowledge(db, settings, p, A, ONE, question)


def _held(c, key=None, base=LA, state="unknown") -> dict[str, dict]:
    out = _ok(c.get(f"{base}/ai-use", headers=W.h(key or f"{A}:admin1"), params={"state": state}))
    assert out["sentence"] == ai_use.SENTENCE[state] and out["counts"][state] >= len(out["items"])
    return {i["id"]: i for i in out["items"]}


def _decide(c, item, answer, key=None, base=LA, note=NOTE):
    return c.post(f"{base}/ai-use", headers=W.h(key or f"{A}:admin1"), json={"items": [{k: item[k] for k in ("kind", "id", "brand_id")}], "answer": answer, "note": note})


def _ready_for_meaning(db, level, iid) -> bool:
    """Would this text be sent out to be prepared for the search by meaning?"""
    with db.scoped(A) as conn:
        return iid in {str(r[0]) for r in conn.execute(text(semantic._SOURCES[level]), {"t": A})}


def test_an_entry_nobody_answered_is_held_until_a_person_says_so(c, db, settings, admin_engine):
    fed = _ok(c.post(LA, headers=W.h(f"{ONE}:editor"), json={"text": "The word MOHNSTERN stands on every rye bag.", "title": "Bags", "brand_id": ONE}), 202)["entry"]
    assert (fed["ai_use"], fed["ai_use_by"]) == ("unknown", None)
    FeedWorker(db, settings, isolation="inline").run_once(20)
    out = _find(db, settings, "MOHNSTERN rye bag")
    assert not [i for i in out["items"] if i["entry_id"] == fed["entry_id"]] and out["left_out"]["ai_use"] == 1
    # people see it, and see what it waits for
    assert _ok(c.get(f"{LA}/{fed['entry_id']}", headers=W.h(f"{A}:viewer")))["state"] == "in_use"
    item = _held(c)[fed["entry_id"]]
    assert (item["kind"], item["name"], item["brand_id"], item["may_decide"]) == ("entry", "Bags", ONE, True)
    assert _held(c, f"{A}:viewer")[fed["entry_id"]]["may_decide"] is False
    # who may answer: not a reader, not another client, and never without a reason
    assert _decide(c, item, "allowed", f"{A}:viewer").status_code == 403
    _err(_decide(c, item, "allowed", f"{B}:admin1"), 403, "SCOPE_DENIED")
    _err(c.get(f"{LA}/ai-use", headers=W.h(f"{B}:admin1")), 403, "SCOPE_DENIED")
    assert _decide(c, item, "allowed", note=" ").status_code == 422
    assert _held(c)[fed["entry_id"]]["ai_use"] == "unknown"
    done = _ok(_decide(c, item, "allowed", f"{ONE}:editor"))
    assert (done["decided"], done["ai_use"]) == (1, "allowed") and fed["entry_id"] not in _held(c)
    now = _held(c, state="allowed")[fed["entry_id"]]
    assert now["ai_use_note"] == NOTE and now["ai_use_by"] and now["ai_use_at"]
    hit = [i for i in _find(db, settings, "MOHNSTERN rye bag")["items"] if i["entry_id"] == fed["entry_id"]]
    assert hit and "MOHNSTERN" in hit[0]["content"]
    with admin_engine.connect() as conn:
        said = conn.execute(text("SELECT event->'detail' FROM audit_log WHERE tenant_id = :t AND event->'envelope'->>'event_type' ="
                                 " 'client.knowledge.ai_use_decided'"), {"t": A}).scalars().all()
    assert [(d["id"], d["from"], d["to"], d["rests_on"]) for d in said] == [(fed["entry_id"], "unknown", "allowed", NOTE)]
    _ok(_decide(c, item, "refused"))
    assert not [i for i in _find(db, settings, "MOHNSTERN rye bag")["items"] if i["entry_id"] == fed["entry_id"]]


def test_the_answer_of_a_source_holds_for_every_text_from_it(c, db, settings):
    src = _ok(c.post(f"{P}/knowledge/sources", headers=W.h("padmin1"), json={"node_id": c.node, "name": f"Mill notes {uuid.uuid4().hex[:6]}", "collector": "manual",
                                                                             "permission_basis": "licensed", "compliance_notes": "test licence"}), 201)
    assert src["ai_use"] == "unknown"
    texts = [_ok(c.post(f"{P}/knowledge/shared", headers=W.h("padmin1"), json={"source_id": src["source_id"], "node_id": c.node, "synthetic": True,
                                                                               "title": f"Stone {n}", "content": f"The stone FELSKORN turns {n} times a minute."}), 201)["item_id"]
             for n in (80, 95)]
    seen = lambda: {i["item_id"] for i in _find(db, settings, "how often turns the stone FELSKORN")["items"]} & set(texts)  # noqa: E731
    assert not seen()
    item = _held(c, "padmin1", LP)[src["source_id"]]
    assert (item["kind"], item["texts"], item["may_decide"]) == ("source", 2, True)
    _err(c.get(f"{LP}/ai-use", headers=W.h(f"{A}:admin1")), 403, "PLATFORM_ADMIN_REQUIRED")
    _ok(_decide(c, item, "allowed", "padmin1", LP))
    assert seen() == set(texts)
    _ok(_decide(c, item, "refused", "padmin1", LP))
    assert not seen()


def test_what_belongs_to_the_whole_client_reaches_a_brand_after_the_answer(c, db, settings):
    adm = W.h(f"{A}:admin1")
    fed = _ok(c.post(LA, headers=adm, json={"text": "The oven of the house is called GLUTVOGEL.", "title": "Oven", "node_id": c.node}), 202)["entry"]
    work = lambda: FeedWorker(db, settings, isolation="inline").run_once(20)  # noqa: E731
    seen = lambda q: {i["content"] for i in _find(db, settings, q)["items"] if i["entry_id"] == fed["entry_id"]}  # noqa: E731
    work()
    assert not seen("oven GLUTVOGEL")
    with db.scoped(A, ONE) as conn:  # a brand reads the text, never the row it came from
        assert conn.execute(text("SELECT count(*) FROM knowledge_entries WHERE entry_id = :e"), {"e": fed["entry_id"]}).scalar() == 0
    _ok(_decide(c, _held(c)[fed["entry_id"]], "allowed"))
    assert len(seen("oven GLUTVOGEL")) == 1
    # a later version of it is under the same answer, and so is the version one goes back to
    _ok(c.post(f"{LA}/{fed['entry_id']}/versions", headers=adm, json={"text": "The oven of the house is called GLUTVOGEL and is lit at three.", "note": "time added"}), 202)
    work()
    assert any("lit at three" in x for x in seen("oven GLUTVOGEL lit at three"))
    with db.scoped(A) as conn:
        kept = conn.execute(text("SELECT DISTINCT ai_use, ai_use_note FROM client_intelligence_items WHERE entry_id = :e"), {"e": fed["entry_id"]}).all()
        assert kept == [("allowed", NOTE)]
    _ok(_decide(c, _held(c, state="allowed")[fed["entry_id"]], "refused"))
    assert not seen("oven GLUTVOGEL lit at three")


def test_a_note_without_a_source_is_asked_too_and_is_shared_only_when_allowed(c, db, settings):
    put = lambda **kw: _ok(c.post(f"{C}/{A}/client-intelligence", headers=W.h(f"{A}:admin1"), json={  # noqa: E731
        "title": f"Counter {uuid.uuid4().hex[:6]}", "content": f"Guests ask for the crust KRUSTENFEE {uuid.uuid4().hex}.", "node_id": c.node, **kw}), 201)["item_id"]
    iid, said = put(), put(ai_use="allowed", ai_use_note="our own words")
    assert not _ready_for_meaning(db, "client", iid) and _ready_for_meaning(db, "client", said)
    hits = {i["item_id"] for i in _find(db, settings, "crust KRUSTENFEE guests")["items"]}
    assert said in hits and iid not in hits
    _ok(c.post(f"{C}/{A}/client-intelligence/{iid}/review", headers=W.h(f"{A}:admin2"), json={"decision": "approve"}))  # true is not yet allowed
    assert iid not in {i["item_id"] for i in _find(db, settings, "crust KRUSTENFEE guests")["items"]}
    pid = _ok(c.post(f"{C}/{A}/promotions", headers=W.h(f"{A}:admin1"), json={"client_item_id": iid, "node_id": c.node}), 201)["promotion_id"]
    _ok(c.post(f"{C}/{A}/promotions/{pid}/consent", headers=W.h(f"{A}:admin2"), json={"statement": "we agree to share this note"}))
    review = lambda: c.post(f"{P}/clients/{A}/promotions/{pid}/review", headers=W.h("padmin1"), json={"decision": "approve"})  # noqa: E731
    _err(review(), 409, "AI_USE_NOT_ALLOWED")
    _ok(_decide(c, _held(c)[iid], "allowed"))
    assert _ok(review())["shared_item_id"] and _ready_for_meaning(db, "client", iid)


def test_research_reaches_brain_only_from_a_source_ai_may_read(c, db, settings, admin_engine):
    ed, at = W.h(f"{ONE}:editor"), {"brand_id": ONE}
    src = _ok(c.post(f"{IH}/sources", headers=ed, params=at, json={"source_type": "manual_entry", "name": "Market walk", "permission_basis": "own_property"}), 201)
    item = _ok(c.post(f"{IH}/items", headers=ed, params=at, json={"item_type": "article", "title": "Rolls called WALDFUNKE sell out", "source_id": src["source_id"],
                                                                  "content": "Rolls called WALDFUNKE are gone before nine."}), 201)["item_id"]
    alone = _ok(c.post(f"{IH}/items", headers=ed, params=at, json={"item_type": "article", "title": "WALDFUNKE heard at the counter", "content": "Heard once."}), 201)["item_id"]
    with admin_engine.begin() as conn:
        conn.execute(text("INSERT INTO trend_signals (tenant_id, brand_id, signal_type, title, description, confidence, status, source_items) VALUES"
                          " (:t, :b, 'custom', 'WALDFUNKE rises', 'seen in one place', 0.6, 'active', CAST(:i AS jsonb))"), {"t": A, "b": ONE, "i": json.dumps([item])})

    def told() -> tuple[set[str], bool]:
        rows = [r for i in hub.evidence_for_topic(db, A, ONE, ["WALDFUNKE"]) for r in i.value]
        trends = [t for i in hub.research_context_for_brand(db, A, ONE) if i.key == "active_trends" for t in i.value]
        refs, _ = hub.research_reference_sample(db, A, ONE)
        assert {r["item_id"] for r in rows} == {r["reference_id"].split(":")[1] for r in refs}
        return {r["item_id"] for r in rows}, any("WALDFUNKE" in t["title"] for t in trends)

    assert told() == (set(), False)
    waits = lambda: (hub.waiting_sources(db, A, ONE), hub.waiting_sources(db, A, TWO), hub.waiting_sources(db, B, f"{B}-one"))  # noqa: E731
    assert waits() == (2, 0, 0)  # the source and what stands alone; nobody else's
    ctx = role_context.gather(db, settings, A, ONE, "A06", "rolls called WALDFUNKE")
    assert ctx["market_waiting"] == 2 and not [m for m in ctx["market"] if m["kind"] == "research"]
    _err(c.post(f"{IH}/items/{item}/promote", headers=ed, params=at), 409, "AI_USE_NOT_ALLOWED")
    held = _held(c)
    assert (held[src["source_id"]]["kind"], held[src["source_id"]]["texts"], held[alone]["kind"]) == ("research_source", 1, "research_item") and item not in held
    assert src["source_id"] in _held(c, f"{ONE}:editor")
    _ok(_decide(c, held[src["source_id"]], "allowed", f"{ONE}:editor"))
    assert told() == ({item}, True) and waits() == (1, 0, 0)
    chunk = _ok(c.post(f"{IH}/items/{item}/promote", headers=ed, params=at))["knowledge_chunk_id"]
    p = principal(actor=f"{A}-reader", roles=("brand_editor",), tenant=A, brand=ONE, prop=None, human=True)
    kept = lambda: chunk in {str(r["chunk_id"]) for r in MemoryIntelligence(db, settings).search(p, ONE, "rolls called WALDFUNKE")}  # noqa: E731
    assert kept()
    _ok(_decide(c, held[src["source_id"]], "refused"))
    assert waits() == (1, 0, 0)  # a no is an answer: it is not named as waiting
    assert told() == (set(), False) and not kept()  # what was taken over into the brand's knowledge stops with its source


def test_a_program_never_answers_and_all_or_nothing_is_recorded(c):
    robot = principal(actor="robot", roles=("brand_editor",), tenant=A, brand=ONE, prop=None, human=False)
    assert ai_use.stated(robot, None)["ai_use"] == "unknown"
    with pytest.raises(ClientError) as e:
        ai_use.stated(robot, "allowed")
    assert e.value.code == "HUMAN_REQUIRED" and not ai_use.may_decide(robot, "client", A, ONE)
    fed = [_ok(c.post(LA, headers=W.h(f"{A}:admin1"), json={"text": f"Pair {uuid.uuid4()}", "title": "Pair"}), 202)["entry"]["entry_id"] for _ in range(2)]
    items = [{"kind": "entry", "id": i} for i in fed]
    _err(c.post(f"{LA}/ai-use", headers=W.h(f"{A}:admin1"), json={"items": [*items, {"kind": "entry", "id": str(uuid.uuid4())}], "answer": "allowed", "note": NOTE}), 404, "NOT_FOUND")
    assert set(fed) <= set(_held(c))
    assert _ok(c.post(f"{LA}/ai-use", headers=W.h(f"{A}:admin1"), json={"items": items, "answer": "refused", "note": "the author said no"}))["decided"] == 2
    assert set(fed) <= set(_held(c, state="refused"))
