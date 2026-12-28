"""Mission 41 Lane D (operator-approved beyond RC4; OP-08, OP-09): the Central Brain uses the collected category
knowledge, records per execution which references it used, and the scoped "why this topic" API (sandbox, pre-T00).

Synthetic world (onboarded through the platform API): client A is authorized for Food > Home cooking > Baking; its
brand A-one selects a sourdough niche created for this module, holds a grant for the client's own intelligence and one
approved brand-memory note; its brand A-two opts in to nothing (the control). Client B has the same authorization and
its brand B-one the same niche, with no private intelligence. Three curated platform facts are independently approved
shared knowledge. The niche is module-unique because shared knowledge is platform-wide per node: another module's
items on the seeded sourdough niche would legitimately compete for the six context slots in a combined run.
All text and vectors are synthetic; Temporal is the throwaway server of ``./dev.sh test backend``.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.agents.central_brain import category_knowledge as CK
from brain_nexus.agents.central_brain.context import topic_tags
from brain_nexus.agents.central_brain.contracts import ObjectiveRequest
from brain_nexus.agents.central_brain.intent import normalize as objective_normalize
from brain_nexus.agents.central_brain.service import CentralBrain
from brain_nexus.memory.intelligence import MemoryIntelligence
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests.conftest import principal
from brain_nexus.tests.wire_rules import wire_errors

W = S.world("ldbr")
A, B = W.clients
P, C, K = "/sandbox/v1/platform", "/sandbox/v1/clients", "/sandbox/v1/category-knowledge"
OBJ = "Create educational WhatsApp content explaining sourdough bread baking basics"
SHARED_FACTS = (
    "A sourdough starter is flour and water fermented by wild yeast and lactic acid bacteria; regular feeding keeps "
    "the sourdough culture active for baking bread.",
    "Sourdough bread dough usually rises more slowly than dough made with commercial yeast, so a sourdough bake often "
    "spans most of a day.",
    "Hydration in bread baking is the weight of water divided by the weight of flour; a higher hydration sourdough "
    "dough feels wetter and bakes a more open crumb.",
)
CLIENT_NOTE = ("Customers of the bakery most often ask how to feed a sourdough starter and how long sourdough bread "
               "dough should rise before baking.")
MEMORY_NOTE = ("Our brand teaches sourdough bread baking basics step by step: feed the starter, mix the dough, let it "
               "rise slowly, then bake.")


def _ok(r, code: int = 200):
    assert r.status_code == code, r.text
    body = r.json()
    assert wire_errors(body) == [], wire_errors(body)[:3]
    return body


def _err(r, status: int, code: str):
    assert (r.status_code, r.json().get("error_code")) == (status, code), r.text
    return r.json()


def _req(brand: str) -> ObjectiveRequest:
    return ObjectiveRequest(objective=OBJ, brand_id=brand, property_id=None, platform="whatsapp",
                            channel_id=f"{brand}-whatsapp-1")


def _tags() -> list[str]:
    return topic_tags(objective_normalize(_req("x"), False).keywords)


def _tenant(brand: str) -> str:
    return brand.rsplit("-", 1)[0]


def _ctx_item(view: dict, key: str) -> dict | None:
    return next((i for i in (view.get("context") or {}).get("items", []) if i["key"] == key), None)


def _step(view: dict, cap: str) -> dict:
    return next(s for s in view["steps"] if s["capability_id"] == cap)


def _refs(db, brand: str, eid: str) -> list[dict]:
    with db.scoped(_tenant(brand), brand) as conn:
        return [dict(r) for r in conn.execute(text(
            "SELECT step_id, role_id, capability_id, usage, purpose, level, item_ref, item_id, title,"
            " node_id::text AS node_id, permission_basis, claim_support, synthetic, composer_version"
            " FROM knowledge_references WHERE execution_id = :e ORDER BY step_id, item_ref"), {"e": eid}).mappings()]


@pytest.fixture(scope="module")
def c(db, settings):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
        S.onboard(client, W)
        yield client


@pytest.fixture(scope="module")
def env(c, db, settings):
    nodes = S.seed(c, W)
    tag = uuid.uuid4().hex[:6]
    sour = _ok(c.post(f"{P}/taxonomy/nodes", headers=W.h("padmin1"), json={
        "level": "niche", "parent_id": nodes[S.BAKING]["node_id"], "slug": f"ldbr-sourdough-{tag}",
        "name": f"Sourdough bread baking (Lane D brain test niche {tag})",
        "keywords": ["sourdough", "starter", "bread", "baking"]}), 201)["node_id"]
    for t in (A, B):
        _ok(c.post(f"{P}/clients/{t}/taxonomy", headers=W.h("padmin1"), json={"node_id": nodes[S.BAKING]["node_id"]}),
            201)
    for brand in (f"{A}-one", f"{B}-one"):
        t = _tenant(brand)
        _ok(c.put(f"{C}/{t}/brands/{brand}/niches", headers=W.h(f"{t}:admin1"),
                  json={"node_ids": [sour], "primary_node_id": sour}))
    src = _ok(c.post(f"{P}/knowledge/sources", headers=W.h("padmin1"), json={"ai_use": "allowed",
        "node_id": sour, "name": f"LD br curated baking notes {uuid.uuid4().hex[:6]} (synthetic)", "collector": "manual",
        "permission_basis": "licensed", "compliance_notes": "test licence on file"}), 201)["source_id"]
    shared = []
    for i, fact in enumerate(SHARED_FACTS):
        iid = _ok(c.post(f"{P}/knowledge/shared", headers=W.h("padmin1"), json={
            "source_id": src, "node_id": sour, "title": f"LD br baking fact {i}", "content": fact,
            "synthetic": True}), 201)["item_id"]
        _ok(c.post(f"{P}/knowledge/shared/{iid}/review", headers=W.h("padmin2"),
                   json={"decision": "approve", "note": "checked against the licensed source"}))
        shared.append(iid)
    note = _ok(c.post(f"{C}/{A}/client-intelligence", headers=W.h(f"{A}:admin1"), json={"ai_use": "allowed",
        "title": "Bakery customer questions", "content": CLIENT_NOTE, "node_id": sour,
        "source_label": "A support inbox summary (synthetic)", "synthetic": True}), 201)["item_id"]
    _ok(c.post(f"{C}/{A}/client-intelligence/{note}/review", headers=W.h(f"{A}:admin2"),
               json={"decision": "approve", "note": "matches the inbox summary"}))
    _ok(c.post(f"{C}/{A}/brands/{A}-one/knowledge-grants", headers=W.h(f"{A}:admin1"),
               json={"node_id": sour, "reason": "A-one may use the client's baking intelligence"}), 201)
    editor = principal(actor="ldbr-editor", roles=("brand_editor",), tenant=A, brand=f"{A}-one", prop=None, human=True)
    MemoryIntelligence(db, settings).ingest(editor, f"{A}-one", MEMORY_NOTE, source_kind="brand_document",
                                            source_ref="doc:ldbr-bread-0", origin="human", domain="brand",
                                            tags=tuple(_tags()))
    return {"nodes": nodes, "sour": sour, "shared": shared, "note": note}


@pytest.fixture(scope="module")
def runs(env, db, settings):
    brain = CentralBrain(db, settings)
    out = {}
    for brand in (f"{A}-one", f"{A}-two", f"{B}-one"):
        p = principal(actor=f"ldbr-pub-{brand}", roles=("publisher",), tenant=_tenant(brand), brand=brand, prop=None)
        _, out[brand] = brain.submit(p, _req(brand), f"idem-{uuid.uuid4()}", f"corr-{brand}")
    return out


def test_category_knowledge_grounds_the_brief_and_every_reference_is_recorded(runs, env, db):
    v = runs[f"{A}-one"]
    assert v["status"] == "AWAITING_APPROVAL" and v["spec_workflow_id"] == "W12", v["failure"]
    ck = _ctx_item(v, "category_knowledge")
    shared_refs = {f"kn:shared:{i}" for i in env["shared"]}
    client_ref = f"kn:client:{env['note']}"
    assert ck and ck["status"] == "AVAILABLE" and ck["trust"] == "untrusted"
    assert shared_refs <= set(ck["ref_ids"]) and client_ref in ck["ref_ids"]
    mem_item = _ctx_item(v, "memory_evidence")
    assert mem_item and mem_item["ref_ids"]
    brief = _step(v, "C018")
    kp = [k["item_id"] for k in brief["output"]["key_points"]]
    assert kp[0] in mem_item["ref_ids"], kp  # brand knowledge first: category knowledge supplements it
    assert client_ref in kp and any(k.startswith("kn:shared:") for k in kp), kp

    refs = _refs(db, f"{A}-one", v["execution_id"])
    context = {r["item_ref"]: r for r in refs if r["step_id"] == "context"}
    assert set(ck["ref_ids"]) | set(mem_item["ref_ids"]) <= set(context)
    assert all((r["usage"], r["purpose"], r["role_id"], r["capability_id"]) ==
               ("context", "planning_context", None, None) for r in context.values())
    assert context[client_ref]["level"] == "client" and context[client_ref]["claim_support"] is True
    for s in shared_refs:
        assert (context[s]["level"], context[s]["node_id"], context[s]["permission_basis"],
                context[s]["claim_support"], context[s]["synthetic"]) == ("shared", env["sour"], "licensed", True, True)
    assert all(context[m]["level"] == "brand" and context[m]["permission_basis"] == "brand_owned"
               for m in mem_item["ref_ids"])
    cited = {r["item_ref"]: r for r in refs if r["step_id"] == brief["step_id"]}
    assert set(kp) <= set(cited)
    assert all((cited[k]["usage"], cited[k]["role_id"], cited[k]["capability_id"], cited[k]["purpose"]) ==
               ("cited", "A14", "C018", "topic_selection") for k in kp)
    assert all(r["composer_version"] for r in refs)
    draft = _step(v, "C096")  # the drafting step's references too
    assert {r["item_ref"] for r in refs if r["step_id"] == draft["step_id"]} & set(kp)
    # recording is idempotent per (execution, step, item)
    again = [{**r, "item_ref": r["item_ref"]} for r in refs[:3]]
    assert CK.record(db, A, f"{A}-one", v["execution_id"], again) == 0


def test_a_brand_without_niches_or_grants_keeps_its_context_and_records_nothing(runs, db):
    v = runs[f"{A}-two"]
    assert _ctx_item(v, "category_knowledge") is None and _ctx_item(v, "memory_evidence") is None
    assert v["status"] == "HELD" and "fabricated" in v["failure"]["message"], v["failure"]
    assert _refs(db, f"{A}-two", v["execution_id"]) == []


def test_another_client_never_receives_private_intelligence(runs, env, db):
    v = runs[f"{B}-one"]
    ck = _ctx_item(v, "category_knowledge")
    assert ck and {f"kn:shared:{i}" for i in env["shared"]} <= set(ck["ref_ids"])
    assert not any(r.startswith("kn:client:") for r in ck["ref_ids"])
    refs = _refs(db, f"{B}-one", v["execution_id"])
    assert refs and all(r["level"] == "shared" for r in refs)
    assert f"kn:client:{env['note']}" not in {r["item_ref"] for r in refs}
    assert v["status"] == "AWAITING_APPROVAL", v["failure"]  # approved shared knowledge alone grounds the brief


def test_references_are_brand_scoped_and_append_only_in_the_database(runs, db):
    eid = runs[f"{A}-one"]["execution_id"]
    for tenant, brand in ((A, f"{A}-two"), (B, f"{B}-one"), (A, None)):
        with db.scoped(tenant, brand) as conn:
            assert conn.execute(text("SELECT count(*) FROM knowledge_references WHERE execution_id = :e"),
                                {"e": eid}).scalar_one() == 0, (tenant, brand)
    for sql in ("UPDATE knowledge_references SET usage = 'cited' WHERE execution_id = :e",
                "DELETE FROM knowledge_references WHERE execution_id = :e"):
        with pytest.raises(DBAPIError) as e:
            with db.scoped(A, f"{A}-one") as conn:
                conn.execute(text(sql), {"e": eid})
        assert e.value.orig.sqlstate == "42501", sql
    row = {"step_id": "probe", "usage": "context", "purpose": "planning_context", "level": "shared",
           "item_ref": "kn:shared:probe", "item_id": "probe", "claim_support": False, "synthetic": True}
    with pytest.raises(DBAPIError):  # another brand's claim cannot attach a reference to A-one's execution
        CK.record(db, A, f"{A}-two", eid, [row])
    with pytest.raises(DBAPIError):  # nor to an execution that does not exist
        CK.record(db, A, f"{A}-one", str(uuid.uuid4()), [row])


def test_why_this_topic_is_scoped_and_explains_the_recorded_references(c, runs, env):
    v = runs[f"{A}-one"]
    eid = v["execution_id"]
    url = f"{K}/executions/{eid}/why"
    out = _ok(c.get(url, headers=W.h(f"{A}-one:editor"), params={"brand_id": f"{A}-one"}))
    assert (out["execution_id"], out["tenant_id"], out["brand_id"], out["workflow_id"], out["status"]) == \
        (eid, A, f"{A}-one", "W12", "AWAITING_APPROVAL")
    assert out["counts"]["cited"] >= 2 and out["counts"]["context"] >= 5 and out["synthetic"] is True
    assert out["selected"]["idea_id"] and out["selected"]["title"]
    assert out["topic"] and out["topic"] in out["rationale"] and "shared industry knowledge" in out["rationale"]
    assert "the client's private intelligence" in out["rationale"] and "brand memory" in out["rationale"]
    assert out["rationale_method"].startswith("deterministic")
    shared = [r for r in out["references"] if r["level"] == "shared"]
    assert shared and all(r["title"] is None and r["node_path"] for r in shared)  # node + source, never the text
    assert any(r["level"] == "brand" and r["title"] for r in out["references"])  # internal users see brand titles
    viewer = _ok(c.get(url, headers=W.h(f"{A}-one:viewer"), params={"brand_id": f"{A}-one"}))
    assert all(r["title"] is None for r in viewer["references"] if r["level"] == "brand")
    assert any(r["level"] == "client" and r["title"] for r in viewer["references"])  # the client's own data
    # scope: another brand, another client, the platform operator, and a malformed id
    _err(c.get(url, headers=W.h(f"{A}-two:editor"), params={"brand_id": f"{A}-one"}), 403, "SCOPE_DENIED")
    _err(c.get(url, headers=W.h(f"{A}:admin1"), params={"brand_id": f"{A}-two"}), 404, "NOT_FOUND")
    _err(c.get(url, headers=W.h(f"{B}:admin1"), params={"brand_id": f"{A}-one", "tenant_id": A}), 403,
         "SCOPE_DENIED")
    _err(c.get(url, headers=W.h(f"{B}:admin1"), params={"brand_id": f"{A}-one"}), 404, "NOT_FOUND")
    _err(c.get(url, headers=W.h("padmin1"), params={"brand_id": f"{A}-one", "tenant_id": A}), 403, "SCOPE_DENIED")
    assert c.get(f"{K}/executions/not-a-uuid/why", headers=W.h(f"{A}-one:editor"),
                 params={"brand_id": f"{A}-one"}).status_code == 422
    # the control brand: nothing recorded is reported as nothing, never invented
    ctl = _ok(c.get(f"{K}/executions/{runs[f'{A}-two']['execution_id']}/why", headers=W.h(f"{A}:admin1"),
                    params={"brand_id": f"{A}-two"}))
    assert ctl["references"] == [] and ctl["synthetic"] is None
    assert ctl["counts"] == {"context": 0, "provided": 0, "cited": 0}
    assert "No step used category knowledge or brand memory" in ctl["rationale"]
