"""What a person said about a text holds for its copies too (TR15-01; throwaway database, synthetic texts): the anonymised copy that every client
reads ends with the text it was made from, an allowed text is not hidden behind one that AI may not read, and only who may answer can answer."""

from __future__ import annotations

import json
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.agents.central_brain.intelligence_hub import brief_context
from brain_nexus.memory import category_insights
from brain_nexus.memory.feed_work import FeedWorker
from brain_nexus.memory.find import find_knowledge
from brain_nexus.sandbox.intelligence_models import BriefRequest
from brain_nexus.sandbox.intelligence_service import IntelligenceService
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests.conftest import principal

W = S.world("m45cp")
A, B = W.clients
P, C = "/sandbox/v1/platform", "/sandbox/v1/clients"
LA, NOTE = f"{C}/{A}/library", "the contract of March allows it"
W.tok["publisher"] = secrets.token_urlsafe(32)
W.table[W.tok["publisher"]] = {"actor_id": f"{A}-publisher", "roles": ["publisher"], "tenant_id": A, "brand_id": f"{A}-one", "human": True}


def _ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


def _err(r, status, code):
    assert (r.status_code, r.json().get("error_code")) == (status, code), r.text


@pytest.fixture(scope="module")
def c(db, settings, admin_engine):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    before = os.environ.get("BN_TEMPORAL_DISPATCH")
    os.environ["BN_TEMPORAL_DISPATCH"] = "queue"
    try:
        with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
            S.onboard(client, W)
            node = S.seed(client, W)[S.SOURDOUGH]["node_id"]
            root = S.nodes_by_path(client, W)[S.BAKING]["node_id"]
            for t in (A, B):
                _ok(client.post(f"{P}/clients/{t}/taxonomy", headers=W.h("padmin1"), json={"node_id": root}), 201)
                _ok(client.put(f"{C}/{t}/brands/{t}-one/niches", headers=W.h(f"{t}:admin1"), json={"node_ids": [node], "primary_node_id": node}))
            _ok(client.post(f"{C}/{A}/brands/{A}-one/knowledge-grants", headers=W.h(f"{A}:admin1"), json={"node_id": node, "reason": "may use it"}), 201)
            client.node = node
            yield client
    finally:
        os.environ.pop("BN_TEMPORAL_DISPATCH") if before is None else os.environ.update(BN_TEMPORAL_DISPATCH=before)
        with admin_engine.begin() as conn:  # every client of the niche reads these: other files of the run must not find them
            conn.execute(text("UPDATE shared_knowledge_items SET status = 'revoked' WHERE status = 'active' AND created_by LIKE :w"), {"w": f"{W.prefix}-%"})


def _seen(db, settings, tenant, word) -> set[str]:
    p = principal(actor=f"{tenant}-reader", roles=("brand_editor",), tenant=tenant, brand=f"{tenant}-one", prop=None, human=True)
    return {i["item_id"] for i in find_knowledge(db, settings, p, tenant, f"{tenant}-one", f"what is known of {word}")["items"] if word in i["content"]}


def _note(c, content, **kw) -> str:
    return _ok(c.post(f"{C}/{A}/client-intelligence", headers=W.h(f"{A}:admin1"), json={"title": "From the counter", "content": content, "node_id": c.node, **kw}), 201)["item_id"]


def _offered(c, iid) -> str:
    """The client proposes and agrees; the platform has not decided."""
    pid = _ok(c.post(f"{C}/{A}/promotions", headers=W.h(f"{A}:admin1"), json={"client_item_id": iid, "node_id": c.node}), 201)["promotion_id"]
    _ok(c.post(f"{C}/{A}/promotions/{pid}/consent", headers=W.h(f"{A}:admin2"), json={"statement": "we agree to share this note"}))
    return pid


def _taken(c, pid):
    return c.post(f"{P}/clients/{A}/promotions/{pid}/review", headers=W.h("padmin1"), json={"decision": "approve"})


def _decide(c, kind, iid, answer, key=None, base=LA):
    return c.post(f"{base}/ai-use", headers=W.h(key or f"{A}:admin1"), json={"items": [{"kind": kind, "id": iid}], "answer": answer, "note": NOTE})


def _shared_note(c, word) -> tuple[str, str]:
    iid = _note(c, f"Guests call the seeded crust {word} and ask for it before noon.", ai_use="allowed", ai_use_note="our own words")
    _ok(c.post(f"{C}/{A}/client-intelligence/{iid}/review", headers=W.h(f"{A}:admin2"), json={"decision": "approve"}))
    return iid, _ok(_taken(c, _offered(c, iid)))["shared_item_id"]


def _library_text(c, db, settings, word) -> tuple[str, str]:
    eid = _ok(c.post(LA, headers=W.h(f"{A}:admin1"), json={"text": f"The house calls its rye starter {word} and feeds it twice a day.", "title": "Starter", "node_id": c.node,
                                                           "ai_use": "allowed", "ai_use_note": "our own words"}), 202)["entry"]["entry_id"]
    FeedWorker(db, settings, isolation="inline").run_once(20)
    _ok(c.post(f"{LA}/{eid}/versions/1/review", headers=W.h(f"{A}:admin2"), json={"decision": "approve"}))
    with db.scoped(A) as conn:
        return eid, str(conn.execute(text("SELECT item_id FROM client_intelligence_items WHERE entry_id = :e"), {"e": eid}).scalar_one())


def test_no_client_reads_the_shared_copy_of_a_text_ai_may_not_read(c, db, settings):
    iid, copy = _shared_note(c, "KORNBLITZ")
    assert copy in _seen(db, settings, B, "KORNBLITZ")
    _ok(_decide(c, "note", iid, "refused"))
    assert not _seen(db, settings, A, "KORNBLITZ") and not _seen(db, settings, B, "KORNBLITZ")
    # the platform cannot say yes where the client said no; the client can
    _err(_decide(c, "note", copy, "allowed", "padmin1", f"{P}/library"), 409, "CLIENT_REFUSED")
    _ok(_decide(c, "note", iid, "allowed"))
    assert copy in _seen(db, settings, B, "KORNBLITZ")
    # what the platform itself refused stays refused, whatever the client says
    _ok(_decide(c, "note", copy, "refused", "padmin1", f"{P}/library"))
    _ok(_decide(c, "note", iid, "refused"))
    _ok(_decide(c, "note", iid, "allowed"))
    assert iid in _seen(db, settings, A, "KORNBLITZ") and copy not in _seen(db, settings, B, "KORNBLITZ")


def test_the_answer_for_a_library_text_reaches_its_shared_copy(c, db, settings):
    eid, iid = _library_text(c, db, settings, "GÄRHELD")
    copy = _ok(_taken(c, _offered(c, iid)))["shared_item_id"]
    assert copy in _seen(db, settings, B, "GÄRHELD")
    _ok(_decide(c, "entry", eid, "refused"))
    assert not _seen(db, settings, B, "GÄRHELD")


@pytest.mark.parametrize("way", ["revoke", "delete"])
def test_a_withdrawn_or_deleted_text_does_not_live_on_in_its_shared_copy(c, db, settings, admin_engine, way):
    if way == "revoke":
        word, (iid, copy) = "SAATKRONE", _shared_note(c, "SAATKRONE")
        url = f"{C}/{A}/client-intelligence/{iid}/revoke"
    else:
        word, (eid, iid) = "HEFEWOLF", _library_text(c, db, settings, "HEFEWOLF")
        copy, url = _ok(_taken(c, _offered(c, iid)))["shared_item_id"], f"{LA}/{eid}/delete"
    assert copy in _seen(db, settings, B, word)
    _ok(c.post(url, headers=W.h(f"{A}:admin1"), json={"reason": f"{A} takes it back"}))
    assert not _seen(db, settings, B, word)
    with admin_engine.connect() as conn:
        r = conn.execute(text("SELECT status, revoked_by, revoke_reason FROM shared_knowledge_items WHERE item_id = :i"), {"i": copy}).one()
        told = conn.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id = :t AND event->'detail'->>'item_id' = :i AND event::text LIKE :a"),
                            {"t": S.OP, "i": copy, "a": f"%{A}%"}).scalar()
    assert r[0] == "revoked" and A not in f"{r[1]} {r[2]}" and told == 0  # everybody may read why; nobody reads whose it was


@pytest.mark.parametrize("way", ["revoke", "delete"])
def test_the_platform_cannot_take_over_what_was_withdrawn_meanwhile(c, db, settings, way):
    if way == "revoke":
        iid = _note(c, "The oven crew calls the first loaf TAGLAIB.", ai_use="allowed", ai_use_note="our own words")
        _ok(c.post(f"{C}/{A}/client-intelligence/{iid}/review", headers=W.h(f"{A}:admin2"), json={"decision": "approve"}))
        url = f"{C}/{A}/client-intelligence/{iid}/revoke"
    else:
        eid, iid = _library_text(c, db, settings, "NACHTTEIG")
        url = f"{LA}/{eid}/delete"
    pid = _offered(c, iid)
    _ok(c.post(url, headers=W.h(f"{A}:admin1"), json={"reason": "not ours to share"}))
    _err(_taken(c, pid), 409, "NOT_PROMOTABLE" if way == "revoke" else "INVALID_STATE")  # a deletion ends the offer itself
    assert not _seen(db, settings, B, "TAGLAIB" if way == "revoke" else "NACHTTEIG")


def test_an_allowed_text_is_found_when_the_one_it_repeats_may_not_be_read(c, db, settings):
    said = "Every guest who buys the round loaf MONDKRUSTE gets the recipe card of the week from the counter"
    first = _note(c, f"{said}.")
    second = _note(c, f"{said} too.", ai_use="allowed", ai_use_note="our own words")
    with db.scoped(A) as conn:
        assert str(conn.execute(text("SELECT semantic_duplicate_of FROM client_intelligence_items WHERE item_id = :i"), {"i": second}).scalar()) == first
    p, now = principal(actor=f"{A}-reader", roles=("brand_editor",), tenant=A, brand=f"{A}-one", prop=None, human=True), datetime.now(timezone.utc)

    def counted(for_ai: bool) -> set[str]:
        rows, _ = category_insights.rows_for(db, p, A, f"{A}-one", since=now - timedelta(days=2), now=now + timedelta(minutes=1), for_ai=for_ai)
        return {str(r["item_id"]) for _, r in rows} & {first, second}

    assert _seen(db, settings, A, "MONDKRUSTE") == {second}
    assert (counted(True), counted(False)) == ({second}, {first})
    _ok(_decide(c, "note", first, "allowed"))
    assert _seen(db, settings, A, "MONDKRUSTE") == {first}  # both may be read: said once
    assert counted(True) == {first}
    _ok(c.post(f"{C}/{A}/client-intelligence/{first}/revoke", headers=W.h(f"{A}:admin1"), json={"reason": "written twice"}))
    assert _seen(db, settings, A, "MONDKRUSTE") == {second}


def test_only_who_may_answer_says_it_when_research_is_added(c):
    at, url = {"brand_id": f"{A}-one"}, "/sandbox/v1/intelligence"
    src = {"source_type": "manual_entry", "name": "Street walk", "permission_basis": "own_property"}
    item = {"item_type": "article", "title": "Heard outside", "content": "People queue at nine."}
    for path, body in (("sources", src), ("items", item)):
        r = c.post(f"{url}/{path}", headers=W.h("publisher"), params=at, json={**body, "ai_use": "allowed", "ai_use_note": NOTE})
        _err(r, 403, "FORBIDDEN")
        assert _ok(c.post(f"{url}/{path}", headers=W.h("publisher"), params=at, json=body), 201)  # without an answer it waits for one
        again = json.loads(json.dumps(body).replace("Street walk", "Street walk 2").replace("Heard outside", "Heard inside").replace("at nine", "at ten"))
        _ok(c.post(f"{url}/{path}", headers=W.h(f"{A}-one:editor"), params=at, json={**again, "ai_use": "allowed", "ai_use_note": NOTE}), 201)


def test_an_ended_source_can_still_be_refused_while_its_texts_are_in_use(c, db, settings):
    pa, base = W.h("padmin1"), f"{P}/library"
    sid = _ok(c.post(f"{P}/knowledge/sources", headers=pa, json={"node_id": c.node, "name": f"Old mill {uuid.uuid4().hex[:6]}", "collector": "manual", "permission_basis": "licensed",
                                                                 "compliance_notes": "test licence", "ai_use": "allowed", "ai_use_note": NOTE}), 201)["source_id"]
    iid = _ok(c.post(f"{P}/knowledge/shared", headers=pa, json={"source_id": sid, "node_id": c.node, "synthetic": True, "title": "Stone",
                                                                "content": "The old stone MAHLRIESE turns slowly."}), 201)["item_id"]
    _ok(c.post(f"{P}/knowledge/sources/{sid}/status", headers=pa, json={"status": "revoked"}))
    assert iid in _seen(db, settings, B, "MAHLRIESE")  # what it brought stays findable, as the page says
    assert sid in {i["id"] for i in _ok(c.get(f"{base}/ai-use", headers=pa, params={"state": "allowed"}))["items"]}
    _ok(_decide(c, "source", sid, "refused", "padmin1", base))
    assert not _seen(db, settings, B, "MAHLRIESE")


_WORDS = (("client_intelligence_items", "title || content"), ("knowledge_promotions", "title || content"), ("shared_knowledge_items", "title || content"),
          ("knowledge_chunks", "content"))


def _kept(admin_engine, word) -> list[str]:
    with admin_engine.connect() as conn:
        return [t for t, col in _WORDS if conn.execute(text(f"SELECT count(*) FROM {t} WHERE {col} LIKE :w"), {"w": f"%{word}%"}).scalar()]


def _offer(admin_engine, pid) -> dict:
    with admin_engine.connect() as conn:
        return dict(conn.execute(text("SELECT * FROM knowledge_promotions WHERE promotion_id = :p"), {"p": pid}).mappings().one())


@pytest.mark.parametrize("way", ["shared", "offered", "taken back before"])
def test_a_deletion_takes_the_words_out_of_what_was_shared_or_offered(c, db, settings, admin_engine, way):
    word = {"shared": "OFENSTERN", "offered": "MEHLMOND", "taken back before": "KRUMENGOLD"}[way]
    eid, iid = _library_text(c, db, settings, word)
    pid = _offered(c, iid)
    if way != "offered":
        copy = _ok(_taken(c, pid))["shared_item_id"]
        assert set(_kept(admin_engine, word)) == {t for t, _ in _WORDS}
    if way == "taken back before":  # by the platform: the copy had ended already, its words had not left
        _ok(c.post(f"{P}/knowledge/shared/{copy}/revoke", headers=W.h("padmin1"), json={"reason": "out of date"}))
    before = _offer(admin_engine, pid)
    _ok(c.post(f"{LA}/{eid}/delete", headers=W.h(f"{A}:admin1"), json={"reason": "gone for good"}))
    assert _kept(admin_engine, word) == []
    if way != "offered":  # one line without words, without a name and without a way back to the client
        with admin_engine.connect() as conn:
            line = dict(conn.execute(text("SELECT * FROM shared_knowledge_items WHERE item_id = :i"), {"i": copy}).mappings().one())
        assert (line["title"], line["content"], line["status"], line["promotion_id"]) == ("(deleted)", "(deleted)", "revoked", None)
        assert line["external_ref"] == f"sha256:{before['content_sha256']}" and line["revoked_at"] and line["revoke_reason"] and A not in str(line)
        _err(c.post(f"{P}/knowledge/shared/{copy}/restore", headers=W.h("padmin2"), json={"reason": "we want it back"}), 409, "DELETED_FOR_GOOD")
    after = _offer(admin_engine, pid)  # who, when and the hash stay
    assert (after["title"], after["content"], after["status"]) == ("(deleted)", "(deleted)", "withdrawn" if way == "offered" else "approved")
    same = set(before) - {"title", "content", "status"}
    assert {k: after[k] for k in same} == {k: before[k] for k in same}
    assert pid not in {x["promotion_id"] for x in _ok(c.get(f"{P}/knowledge/promotions", headers=W.h("padmin1")))["promotions"]}
    if way == "shared":  # added again, the same text can be shared again
        _, iid = _library_text(c, db, settings, word)
        assert _ok(_taken(c, _offered(c, iid)))["shared_item_id"] in _seen(db, settings, B, word)


def test_the_words_of_an_offer_change_in_no_other_way(c, db, settings, admin_engine):
    iid = _note(c, "The night shift calls the scale ZEIGERLING.", ai_use="allowed", ai_use_note="our own words")
    _ok(c.post(f"{C}/{A}/client-intelligence/{iid}/review", headers=W.h(f"{A}:admin2"), json={"decision": "approve"}))
    kept = _offered(c, iid)
    eid, lid = _library_text(c, db, settings, "BACKFUNKE")
    gone = _offered(c, lid)
    _ok(c.post(f"{LA}/{eid}/delete", headers=W.h(f"{A}:admin1"), json={"reason": "gone for good"}))
    out = "title = '(deleted)', content = '(deleted)'"
    for pid, change in ((kept, f"{out}, status = 'withdrawn'"), (kept, "content = 'other words'"), (gone, f"{out}, content_sha256 = repeat('0', 64)"),
                        (gone, f"{out}, consent_by = 'somebody'"), (gone, f"{out}, status = 'proposed'"), (gone, "content = 'other words'")):
        with pytest.raises(DBAPIError, match="immutable|not allowed|final"), admin_engine.begin() as conn:
            conn.execute(text(f"UPDATE knowledge_promotions SET {change} WHERE promotion_id = :p"), {"p": pid})
    assert "ZEIGERLING" in _offer(admin_engine, kept)["content"]
    copy = _ok(_taken(c, kept))["shared_item_id"]
    for change in ("promotion_id = NULL", "promotion_id = NULL, status = 'revoked'", "promotion_id = NULL, title = '(deleted)', content = '(deleted)'"):
        with pytest.raises(DBAPIError, match="kind_check"), admin_engine.begin() as conn:  # the pointer goes only with the end and the words
            conn.execute(text(f"UPDATE shared_knowledge_items SET {change} WHERE item_id = :i"), {"i": copy})


def test_a_brief_reaches_ai_only_when_it_may_read_what_the_brief_was_made_from(c, db, settings):
    one, ed = f"{A}-one", W.h(f"{A}-one:editor")
    at, url = {"brand_id": one}, "/sandbox/v1/intelligence"
    ids = [_ok(c.post(f"{url}/items", headers=ed, params=at, json={"item_type": "article", "title": f"BRIEFKORN {n}", "content": f"Heard {n} at the counter."}), 201)["item_id"]
           for n in ("first", "second")]
    made = IntelligenceService(db, settings).generate_brief(W.p(f"{one}:editor"), one, BriefRequest(brief_type="ad_hoc", title="What was heard"))
    assert "BRIEFKORN" in json.dumps(made["sections"]) and set(ids) <= set(made["item_ids"])

    def told() -> list[str]:
        return [i.value["brief_id"] for i in brief_context(db, A, one)]

    def say(ref, answer):
        r = c.post(f"{LA}/ai-use", headers=W.h(f"{A}:admin1"), json={"items": [{"kind": "research_item", "id": ref, "brand_id": one}], "answer": answer, "note": NOTE})
        _ok(r)

    others = [i for i in made["item_ids"] if i not in ids]
    assert told() == []  # nobody has answered
    with db.scoped(A, one) as conn:  # what other tests of this file left in the brand
        alone = set(conn.execute(text("SELECT CAST(item_id AS text) FROM research_items WHERE source_id IS NULL")).scalars())
    for i in (ids[0], *(set(others) & alone)):
        say(i, "allowed")
    assert told() == []  # one of two is not enough
    say(ids[1], "allowed")
    assert told() == [str(made["brief_id"])]
    say(ids[0], "refused")
    assert told() == []


def test_a_text_whose_shared_copy_was_taken_back_says_why_it_is_not_shared_again(c, db, settings):
    iid, copy = _shared_note(c, "RINDENLIED")

    def again():
        return c.post(f"{C}/{A}/promotions", headers=W.h(f"{A}:admin1"), json={"client_item_id": iid, "node_id": c.node})

    _err(again(), 409, "ALREADY_SHARED")
    _ok(c.post(f"{P}/knowledge/shared/{copy}/revoke", headers=W.h("padmin1"), json={"reason": "out of date"}))
    r = again()
    _err(r, 409, "SHARED_BEFORE")
    assert "in new words" in r.json()["message"]
    # the way the answer names: a new text in new words, checked and offered like any other
    new = _note(c, "RINDENLIED is what regulars call our seeded loaf; most ask for it in the morning.", ai_use="allowed", ai_use_note="our own words")
    _ok(c.post(f"{C}/{A}/client-intelligence/{new}/review", headers=W.h(f"{A}:admin2"), json={"decision": "approve"}))
    assert _ok(_taken(c, _offered(c, new)))["shared_item_id"] in _seen(db, settings, B, "RINDENLIED")
