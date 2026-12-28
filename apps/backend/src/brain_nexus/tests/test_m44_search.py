"""Mission 44 (D-09, D-15): stored knowledge is found by a real question, in English and in Hindi.

Throwaway database, no network, no key, no spend. By words: word forms, words with one meaning in both languages, misspelt
words. By meaning: a stand-in for the provider whose vectors follow a small table of ideas, once as the mock provider and
once behind the owner's development authorization; what is tested is when it may be asked, what is sent, what is stored and
what the search does with it, never the quality of a real model.
"""

from __future__ import annotations

import json
import uuid
import zlib
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.agents.central_brain import topic_choice as TC
from brain_nexus.connectors import development_mode as dev
from brain_nexus.connectors.mock_adapter import MockAdapter
from brain_nexus.connectors.provider_gateway import ProviderGateway
from brain_nexus.connectors.provider_types import Operation, ProviderResponse, RateSnapshot, Usage
from brain_nexus.core.clients import ClientError
from brain_nexus.memory import search, semantic
from brain_nexus.memory.brand_memory import BrandMemory, about, rank_by_topic
from brain_nexus.memory.category_knowledge import CategoryKnowledgeAdapter, KnowledgeComposer
from brain_nexus.memory.find import find_knowledge
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests import m43_automation_support as A
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m41_le_benchmark_live_db import (  # noqa: F401 - fixtures
    ENV_ON, SHA, _in, live_gw, operator, people, scope)
from brain_nexus.tests.test_m44_development_mode import mark
from brain_nexus.tests.wire_rules import wire_errors

FACTS = [
    ("How a SIP works", "A systematic investment plan puts a fixed amount in a mutual fund on the same day every month."),
    ("Three to six months of expenses", "An emergency fund in a savings account pays the bills when the income stops."),
    ("What the expense ratio costs you", "The expense ratio is a yearly charge taken from the fund. A small gap grows over 20 years."),
    ("Term insurance in five minutes", "Pure life cover pays the family if the earner dies. It is cheap when bought early."),
    ("Why one company is not enough", "Diversification means holding many shares, bonds and gold, so that one loss hurts less."),
    ("The old and the new tax regime", "Deductions such as 80C exist only in the old income tax regime."),
    ("Pay every EMI on time", "The credit score falls after one late payment and recovers slowly."),
    ("महंगाई और आपका पैसा", "महंगाई बढ़ने पर बैंक में रखे पैसे की कीमत हर साल घटती है।"),
    ("एसआईपी की शुरुआत", "हर महीने छोटी रकम से म्यूचुअल फंड में निवेश शुरू किया जा सकता है।"),
    ("सिबिल स्कोर सुधारना", "समय पर किस्त भरने से क्रेडिट स्कोर बेहतर होता है।"),
    ("बच्चों की पढ़ाई के लिए बचत", "कॉलेज की फीस के लिए पहले से योजना बनाएं और अलग खाता रखें।"),
    ("स्वास्थ्य बीमा क्यों ज़रूरी है", "अस्पताल का एक बड़ा बिल पूरी बचत खत्म कर सकता है।")]
QUESTIONS = [
    ("how can I start monthly investing with a small amount?", {"How a SIP works", "एसआईपी की शुरुआत"}),
    ("how much money should I keep for emergencies", {"Three to six months of expenses"}),
    ("do fund charges eat my returns", {"What the expense ratio costs you"}),
    ("who pays my family if I die", {"Term insurance in five minutes"}),
    ("how do I save income tax", {"The old and the new tax regime"}),
    ("diversifcation of a portfolio", {"Why one company is not enough"}),
    ("mutal fund expens ratio", {"What the expense ratio costs you"}),
    ("late loan instalment and my cibil", {"Pay every EMI on time", "सिबिल स्कोर सुधारना"}),
    ("एसआईपी क्या है", {"How a SIP works", "एसआईपी की शुरुआत"}),
    ("महँगाई से पैसे की कीमत क्यों घटती है", {"महंगाई और आपका पैसा"}),
    ("इमरजेंसी फंड कितना होना चाहिए", {"Three to six months of expenses"}),
    ("टर्म इंश्योरेंस कब लें", {"Term insurance in five minutes"}),
    ("क्रेडिट स्कोर कैसे बढ़ाएं", {"सिबिल स्कोर सुधारना", "Pay every EMI on time"}),
    ("बच्चे की पढाई के लिये पैसा कैसे जोड़ें", {"बच्चों की पढ़ाई के लिए बचत"}),
    ("अस्पताल के बिल से बचत कैसे बचाएं", {"स्वास्थ्य बीमा क्यों ज़रूरी है"}),
    ("टैक्स कैसे बचाएं", {"The old and the new tax regime"})]
IDIOM = "do not put all your eggs in one basket"  # no word of it is in the right item: only its meaning is
W = S.world("m44se", 2)
ONE, TWO = W.clients
K, P, C = "/sandbox/v1/category-knowledge", "/sandbox/v1/platform", "/sandbox/v1/clients"
IDEAS = [("egg", "basket", "diversification"), ("family", "dies", "life cover"), ("tax",), ("emergency",), ("expense ratio",),
         ("sip", "एसआईपी", "systematic"), ("महंगाई",), ("score", "स्कोर")]
MOCK = {"BN_MEMORY_EMBEDDING_PROVIDER": "mock", "BN_MEMORY_EMBEDDING_MODEL_ID": "ideas", "BN_MEMORY_EMBEDDING_DIM": "40"}
REAL = {"BN_MEMORY_EMBEDDING_PROVIDER": "openai", "BN_MEMORY_EMBEDDING_MODEL_ID": "text-embedding-3-small",
        "BN_MEMORY_EMBEDDING_DIM": "40"}


def idea(t: str) -> tuple[float, ...]:
    v = [1.0 if any(w in t.lower() for w in ws) else 0.0 for ws in IDEAS]
    other = [0.0] * 32  # a text without an idea of the table is alike to nothing but itself
    if not any(v):
        other[zlib.crc32(t.encode()) % 32] = 1.0
    return (*v, *other)


class Ideas(MockAdapter):
    """The mock provider with vectors that follow ``IDEAS``; keeps what it was sent."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.sent: list[tuple[str, ...]] = []

    def answer(self, r):
        if r.operation is not Operation.EMBEDDING:
            return super().answer(r)
        self.sent.append(r.input_texts)
        return super().answer(r).model_copy(update={"embeddings": tuple(idea(t) for t in r.input_texts)})


class RealIdeas:
    """The same behind the real-provider path."""

    synthetic, provider_id, supported_operations = False, "openai", frozenset({Operation.EMBEDDING})

    def __init__(self):
        self.sent: list[tuple[str, ...]] = []

    def execute(self, r, *, timeout_s, cancel):
        self.sent.append(r.input_texts)
        return ProviderResponse(idempotency_key=r.idempotency_key, provider_id="openai", model_id=r.model_id,
                                operation=r.operation, embeddings=tuple(idea(t) for t in r.input_texts), latency_ms=1,
                                usage=Usage(input_units=sum(len(t) for t in r.input_texts) // 4, output_units=0), synthetic=False)


# ---- the search itself ---------------------------------------------------------------------------------------------------
def test_hindi_words_keep_their_vowel_signs():
    assert search.tokens("बच्चों की पढ़ाई, किताबें।") == ["बच्चों", "की", "पढाई", "किताबें"]
    assert search.tokens("महँगाई") == search.tokens("महंगाई") and search.stem("किताबें") == search.stem("किताब")
    assert search.stem(search.fold("पैसा")) == search.stem("पैसे") and len(set(map(search.stem, ("कर", "किराया", "कीमत")))) == 3
    assert search.stems("investing invested investors taxes savings")[:2] == ["invest", "invest"]


@pytest.mark.parametrize("q,right", QUESTIONS)
def test_a_real_question_finds_its_item_among_the_first_three(q, right):
    rows = [{"title": t, "content": c} for t, c in FACTS]
    found = search.ranked(rows, q)[:3]
    assert right & {r["title"] for r, m in found if m.relevance > 0}, [(r["title"], m.relevance) for r, m in found]
    assert found[0][1].words  # the person sees what matched


def test_words_do_not_understand_an_idiom_and_do_not_pretend_to():
    rows = [{"title": t, "content": c} for t, c in FACTS]
    assert not [m for _, m in search.ranked(rows, IDIOM) if m.hit]


def test_the_brands_own_items_are_found_without_a_tag():
    rows = [{"item_id": str(i), "title": t, "content": c, "tags": []} for i, (t, c) in enumerate(FACTS)]
    assert about(rows, "loan instalments and the cibil score")[0]["title"] in ("Pay every EMI on time", "सिबिल स्कोर सुधारना")
    assert about(rows, "sourdough starter") == [] and rank_by_topic(rows, "sourdough starter") == rows


# ---- in the product --------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m44se-runs")))
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("m44se-media")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m44se-cfg") / "absent.json"))
    for k in MOCK:
        mp.delenv(k, raising=False)
    with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
        S.onboard(client, W)
        nodes = S.seed(client, W)
        node = nodes[S.FOREX_BEGINNERS]["node_id"]
        for cid in W.clients:
            admin = W.h(f"{cid}:admin1")
            A.ok(client.post(f"{P}/clients/{cid}/taxonomy", headers=W.h("padmin1"), json={"node_id": nodes[S.TRADING]["node_id"]}), 201)
            A.ok(client.put(f"{C}/{cid}/brands/{cid}-one/niches", headers=admin, json={"node_ids": [node], "primary_node_id": node}))
            A.ok(client.post(f"{C}/{cid}/brands/{cid}-one/knowledge-grants", headers=admin, json={"node_id": node, "reason": "own notes"}), 201)
        for title, content in FACTS:
            iid = A.ok(client.post(f"{C}/{ONE}/client-intelligence", headers=W.h(f"{ONE}:admin1"), json={"ai_use": "allowed",
                "title": title, "content": content, "node_id": node, "source_label": "synthetic notes", "synthetic": True}), 201)["item_id"]
            A.ok(client.post(f"{C}/{ONE}/client-intelligence/{iid}/review", headers=W.h(f"{ONE}:admin2"),
                             json={"decision": "approve", "note": "checked"}))
        yield client
    mp.undo()


def compose(c, q: str, cid: str = ONE, **kw) -> dict:
    return A.ok(c.post(f"{K}/compose", headers=W.h(f"{cid}-one:editor"), json={
        "tenant_id": cid, "brand_id": f"{cid}-one", "query": q, "levels": ["shared", "client"], "k": 3, **kw}))


def test_the_page_finds_the_item_says_why_and_how_it_searched(c):
    for q, right in QUESTIONS:
        out = compose(c, q)
        assert right & {i["title"] for i in out["items"] if i["found_by"]}, (q, [(i["title"], i["relevance"]) for i in out["items"]])
        assert out["search"] == {"mode": "words", "code": "NOT_CONFIGURED", "reason": "no model for meaning is chosen",
                                 "space_id": None, "test_vectors": False}
    # the other client has none of it; what other tests left in the shared knowledge shares no word with the question
    assert not {t for t, _ in FACTS} & {i["title"] for i in compose(c, QUESTIONS[0][0], TWO)["items"]}


def test_what_neither_a_word_nor_the_meaning_found_is_not_shown_and_not_given_to_a_piece(c, db, settings):
    q = "zwetschgen quarkauflauf"  # nothing of the knowledge speaks about it
    out = compose(c, q)
    assert out["items"] == []
    seen = find_knowledge(db, settings, W.p(f"{ONE}-one:editor"), ONE, f"{ONE}-one", q, levels=("shared", "client"))
    assert seen["items"] == [] and seen["left_out"]["unrelated"] > 0  # it says how many were set aside
    got = CategoryKnowledgeAdapter(db, settings).context_value(W.p(f"{ONE}-one:editor"), f"{ONE}-one", topic=q, keywords=(), objective_text=q)
    assert got["items"] == []


def test_the_platform_changes_the_words_and_nobody_else(c, db):
    q = "what is a rainy season jar"
    right = "Three to six months of expenses"
    assert right not in {i["title"] for i in compose(c, q)["items"] if i["relevance"] > 0.3}
    body = {"en": ["emergency fund", "rainy season jar"], "hi": ["आपातकालीन फंड"], "active": True}
    assert c.put(f"{P}/search-terms/emergency_fund", headers=W.h(f"{ONE}:admin1"), json=body).status_code == 403
    assert c.put(f"{P}/search-terms/emergency_fund", headers=W.h("padmin1"), json={**body, "en": ["?!"]}).status_code == 422
    out = A.ok(c.put(f"{P}/search-terms/emergency_fund", headers=W.h("padmin1"), json=body))
    try:
        assert (out["source"], out["version"]) == ("platform", 1) and compose(c, q)["items"][0]["title"] == right
        groups = A.ok(c.get(f"{P}/search-terms", headers=W.h("padmin1")))["groups"]
        assert not wire_errors({"groups": groups}) and not wire_errors(out)  # else the page cannot be shown after the first change
        assert len(groups) == len(search.default_groups()) and next(g for g in groups if g["key"] == "sip")["source"] == "file"
        with db.scoped(ONE) as conn, pytest.raises(DBAPIError):  # not the platform's transaction
            conn.execute(text("UPDATE search_terms SET active=false WHERE key='emergency_fund'"))
            conn.execute(text("INSERT INTO search_terms (key, tenant_id, en, updated_by) VALUES ('x', :t, '{a}', 'x')"), {"t": ONE})
    finally:
        g = next(g for g in search.default_groups() if g["key"] == "emergency_fund")
        A.ok(c.put(f"{P}/search-terms/emergency_fund", headers=W.h("padmin1"), json={"en": list(g["en"]), "hi": list(g["hi"])}))


def test_the_next_piece_uses_the_found_item_and_names_it(c, db, settings, admin_engine):
    p = W.p(f"{ONE}-one:editor")
    pick = TC.choose(db, settings, p, ONE, f"{ONE}-one", "saving for a job loss or another emergency", "shorts")
    assert pick["selected"]["topic"] == "Three to six months of expenses", pick["reason"]
    assert pick["search"]["mode"] == "words" and "Three to six months of expenses" in pick["reason"]
    hindi = TC.choose(db, settings, p, ONE, f"{ONE}-one", "महँगाई और बचत", "longform")
    assert hindi["selected"]["topic"] == "महंगाई और आपका पैसा" and hindi["language"] == "hi"
    # the brand's own item without any fitting tag, and a whole production run on it: the script says it, the page names it
    with admin_engine.begin() as conn:
        conn.execute(text("INSERT INTO properties VALUES (:p, :t, :b, :s, 'STANDARD') ON CONFLICT DO NOTHING"),
                     {"p": f"{ONE}-prop", "t": ONE, "b": f"{ONE}-one", "s": f"{ONE}-prop"})
    fact = "The credit score falls after one late payment and recovers slowly."
    A.ok(c.post("/sandbox/v1/knowledge/items", headers=W.h(f"{ONE}-one:editor"), json={
        "brand_id": f"{ONE}-one", "kind": "knowledge", "title": "Pay every EMI on time", "content": fact,
        "source_ref": "synthetic:m44:emi", "topic": "borrowing"}), 201)
    v = A.ok(c.post("/sandbox/v1/production/runs", headers=W.h(f"{ONE}-one:editor", idem=True), json={
        "brand_id": f"{ONE}-one", "property_id": f"{ONE}-prop", "pipeline": "shorts", "topic": "late loan instalments and my cibil",
        "topic_source": "knowledge"}), 202)
    st = {s["key"]: s for s in v["stages"]}
    assert "Pay every EMI on time" in {s["evidence"].get("selected_topic") for s in v["stages"]}, [s["reason"] for s in v["stages"]]
    eid = st["agent_delegation"]["evidence"]["execution_id"]
    with db.scoped(ONE, f"{ONE}-one") as conn:
        steps = conn.execute(text("SELECT steps FROM brain_executions WHERE execution_id=CAST(:e AS uuid)"), {"e": eid}).scalar()
    beats = next(s["output"]["beats"] for s in steps if s["capability_id"] == "C021")
    assert "credit score falls after one late payment" in json.dumps(beats).lower()
    why = A.ok(c.get(f"{K}/executions/{eid}/why?brand_id={ONE}-one&tenant_id={ONE}", headers=W.h(f"{ONE}-one:editor")))
    assert "Pay every EMI on time" in {r["title"] for r in why["references"] if r["usage"] == "cited"}, why["rationale"]


# ---- by meaning --------------------------------------------------------------------------------------------------------------
@pytest.fixture
def mock_space(c, db, settings, admin_engine, monkeypatch):
    for k, v in MOCK.items():
        monkeypatch.setenv(k, v)
    with admin_engine.begin() as conn:
        conn.execute(text("INSERT INTO memory_embedding_spaces (space_id, provider, model_id, dim, normalization, status, synthetic)"
                          " VALUES ('mock:ideas:40', 'mock', 'ideas', 40, 'l2', 'VERIFIED', true) ON CONFLICT DO NOTHING"))
        for t in ("semantic_vectors", "semantic_queries", "semantic_index_jobs"):
            conn.execute(text(f"DELETE FROM {t}"))
    ad = Ideas()
    gw = ProviderGateway(db, settings, mock_adapter=ad)
    monkeypatch.setattr(semantic, "_gateway", lambda *_a: gw)
    return SimpleNamespace(ad=ad, gw=gw, p=W.p(f"{ONE}:admin1"))


def test_meaning_finds_what_no_word_finds(c, db, mock_space):
    before = compose(c, IDIOM)
    assert before["search"]["code"] == "NOT_INDEXED" and mock_space.ad.sent == []
    st = A.ok(c.get(f"{K}/search-state?levels=client", headers=W.h(f"{ONE}:admin1")))
    assert (st["mode"], st["passages_missing"], st["may_start"], st["test_vectors"]) == ("words", len(FACTS), True, True)
    job = A.ok(c.post(f"{K}/semantic-index", headers=W.h(f"{ONE}:admin1"), json={"levels": ["client"], "max_microcredits": 100_000}))
    assert (job["status"], job["done"], job["batches"]) == ("FINISHED", len(FACTS), 1)
    out = compose(c, IDIOM)
    top = out["items"][0]
    assert (top["title"], top["meaning"], out["search"]["mode"]) == ("Why one company is not enough", True, "meaning")
    assert out["search"]["test_vectors"] is True  # never shown as a real model
    n = len(mock_space.ad.sent)
    compose(c, IDIOM)
    assert len(mock_space.ad.sent) == n  # the question's vector is stored
    for q, right in QUESTIONS:  # and nothing that words find is lost
        assert right & {i["title"] for i in compose(c, q)["items"]}, q
    st = A.ok(c.get(f"{K}/search-state?levels=client", headers=W.h(f"{ONE}:admin1")))
    assert (st["mode"], st["passages_missing"], st["start_refusal"]) == ("meaning", 0, "everything is prepared")
    # another client neither sees nor inherits any of it
    with db.scoped(TWO, f"{TWO}-one") as conn:
        assert conn.execute(text("SELECT count(*) FROM semantic_vectors")).scalar() == 0
    assert compose(c, IDIOM, TWO)["search"]["code"] == "NOT_INDEXED"


def test_preparing_stops_goes_on_and_never_sends_a_text_twice(c, db, settings, mock_space, monkeypatch, admin_engine):
    monkeypatch.setattr(semantic, "BATCH", 5)
    run = lambda **kw: semantic.run_index(db, settings, mock_space.p, None, ["client"], max_microcredits=10**6, **kw)  # noqa: E731
    first = run(max_batches=1)
    assert (first["status"], first["done"], first["passages"]) == ("PAUSED", 5, len(FACTS)) and "start again" in first["reason"]
    boom = iter([None, 1])
    answer = mock_space.ad.answer
    monkeypatch.setattr(mock_space.ad, "answer", lambda r: 1 / 0 if next(boom, None) else answer(r))
    second = run()  # one batch arrives, the next one fails
    assert (second["job_id"], second["status"], second["done"]) == (first["job_id"], "PAUSED", 10) and second["reason"].startswith("stopped:")
    monkeypatch.setattr(mock_space.ad, "answer", answer)
    third = run()
    assert (third["status"], third["done"], third["attempts"]) == ("FINISHED", len(FACTS), 3)
    texts = [t for b in mock_space.ad.sent for t in b]
    assert len(texts) == len(set(texts)) == len(FACTS)
    # the same text under another item costs nothing; a changed text is no longer compared until it is prepared again
    with db.scoped(ONE) as conn:
        iid = conn.execute(text("SELECT item_id FROM client_intelligence_items WHERE tenant_id=:t AND title=:n"),
                           {"t": ONE, "n": FACTS[4][0]}).scalar()
    with admin_engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("UPDATE semantic_vectors SET item_id=gen_random_uuid() WHERE item_id=:i"), {"i": iid})
    again = run()
    assert (again["status"], again["reused"], again["batches"]) == ("FINISHED", 1, 0)
    bp = W.p(f"{ONE}-one:editor")
    near = semantic.look(db, settings, bp, f"{ONE}-one", IDIOM, levels=("client",))
    assert near.closeness("client", str(iid), semantic.item_text(*FACTS[4])) == 1.0
    assert near.closeness("client", str(iid), "another text") is None


def test_two_spaces_are_never_compared(c, db, settings, mock_space, monkeypatch):
    semantic.run_index(db, settings, mock_space.p, None, ["client"], max_microcredits=10**6)
    monkeypatch.setenv("BN_MEMORY_EMBEDDING_MODEL_ID", "other-ideas")
    assert compose(c, IDIOM)["search"]["code"] == "NOT_REGISTERED"
    with pytest.raises(ClientError, match="not been authorized"):
        semantic.run_index(db, settings, mock_space.p, None, ["client"], max_microcredits=10**6)


def test_who_may_prepare_what(c, db, settings, mock_space):
    post = lambda key, **b: c.post(f"{K}/semantic-index", headers=W.h(key), json={"max_microcredits": 0, **b}).status_code  # noqa: E731
    assert post(f"{ONE}-one:editor", levels=["client"]) == 403 and post(f"{ONE}:admin1", levels=["shared"]) == 403
    assert post(f"{ONE}-one:viewer", brand_id=f"{ONE}-one", levels=["brand"]) == 403
    assert post(f"{ONE}-one:editor", brand_id=f"{ONE}-two", levels=["brand"]) in (403, 404)
    assert post("pbot", levels=["shared"]) == 403 and post(f"{ONE}:admin1", levels=["brand"]) == 422


def test_a_real_model_needs_the_owner_and_the_named_person(db, settings, admin_engine, scope, monkeypatch):  # noqa: F811
    drop_m44_rows(admin_engine)
    for k, v in REAL.items():
        monkeypatch.setenv(k, v)
    tn, b = scope("sem")
    op, ad = operator(tn, b), RealIdeas()
    gw = live_gw(db, settings, {"openai": ad})
    gw.rates[("openai", REAL["BN_MEMORY_EMBEDDING_MODEL_ID"])] = RateSnapshot(
        provider_id="openai", model_id=REAL["BN_MEMORY_EMBEDDING_MODEL_ID"], version="t", unit="1k_tokens",
        input_microcredits_per_unit=20, output_microcredits_per_unit=0, source="OWNER_VERIFIED")
    monkeypatch.setattr(semantic, "_gateway", lambda *_a: gw)
    with db.scoped(tn, b) as conn:
        for t, body in FACTS:
            conn.execute(text("INSERT INTO memory_items (item_id, tenant_id, brand_id, content, embedding, trust, kind, title, status,"
                              " content_sha256, source_ref, version) VALUES (:i, :t, :b, :c, '[1,0,0,0,0,0,0,0]', 'trusted', 'knowledge',"
                              " :n, 'active', :h, 'synthetic:m44', 1)"),
                         {"i": uuid.uuid4(), "t": tn, "b": b, "c": body, "n": t, "h": semantic.sha(body)})
    run = lambda who=op: semantic.run_index(db, settings, who, b, ["brand"], max_microcredits=50_000)  # noqa: E731
    st = semantic.state(db, settings, op, b, ["brand"])
    assert (st["code"], st["may_start"]) == ("NOT_REGISTERED", False) and "not authorized" in st["start_refusal"]
    with pytest.raises(ClientError, match="NOT_AUTHORIZED|authorized"):
        run()
    with db.scoped(tn) as conn, pytest.raises(DBAPIError, match="EMBEDDING_MODEL_NOT_AUTHORIZED"):
        conn.execute(text("SELECT register_embedding_space('openai', 'text-embedding-3-small', 40)"))
    assert ad.sent == []
    mark(admin_engine, tn)
    w = people(tn)
    try:
        dev.authorize(db, settings, w["owner"], w["h_owner"], environ=ENV_ON, operator_actor_id=w["op_id"], operator_name="Opal Operator",
                      limits={"openai": {"total": 100_000, "per_request": 50_000, "per_run": 100_000, "daily": 100_000, "requests": 20}},
                      models={"openai": [REAL["BN_MEMORY_EMBEDDING_MODEL_ID"]]}, config_sha256={"openai": SHA}, expires_at=_in(days=1),
                      evidence_ref="decision:m44-development-test", facts=None)
        machine = operator(tn, b, human=False)
        with pytest.raises(ClientError):
            run(machine)
        assert semantic.state(db, settings, op, b, ["brand"])["may_start"] and ad.sent == []
        job = run()
        assert (job["status"], job["done"], len(ad.sent)) == ("FINISHED", len(FACTS), 1) and job["spent_microcredits"] > 0
        with db.scoped(tn) as conn:
            who = conn.execute(text("SELECT verified_by, synthetic FROM memory_embedding_spaces WHERE model_id='text-embedding-3-small'")).one()
            assert tuple(who) == (w["owner"].actor_id, False) and dev.committed(conn, "openai") == job["spent_microcredits"]
        # a schedule asks nothing new of the provider; what the person asked before is answered from the stored vector
        no = semantic.look(db, settings, machine, b, IDIOM, levels=("brand",))
        assert no.code == "NOT_AUTHORIZED" and "named operator" in no.reason and len(ad.sent) == 1
        yes = semantic.look(db, settings, op, b, IDIOM, levels=("brand",))
        assert yes.used and not yes.synthetic and len(ad.sent) == 2
        assert semantic.look(db, settings, machine, b, IDIOM, levels=("brand",)).near == yes.near and len(ad.sent) == 2
        rows = BrandMemory(db).knowledge(op, b, ("knowledge",), limit=50)
        assert rank_by_topic(rows, IDIOM, yes)[0]["title"] == "Why one company is not enough"
        with db.scoped(tn) as conn:
            assert conn.execute(text("SELECT count(*) FROM development_shutdowns")).scalar() == 0  # no search ended the test
    finally:
        with admin_engine.begin() as conn:
            for t in ("semantic_vectors", "semantic_queries", "semantic_index_jobs"):
                conn.execute(text(f"DELETE FROM {t}"))
            conn.execute(text("DELETE FROM memory_embedding_spaces WHERE provider='openai'"))
        drop_m44_rows(admin_engine)


def test_long_items_are_quoted_where_they_answer():
    long = "\n\n".join([f"Paragraph {i} about bookkeeping and office supplies. " * 8 for i in range(6)] + [FACTS[1][1]])
    q = search.Query.of("emergency fund")
    assert FACTS[1][1] in search.best_passage(q, long, 1200) and KnowledgeComposer is not None
