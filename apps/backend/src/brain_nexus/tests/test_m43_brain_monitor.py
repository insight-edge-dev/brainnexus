"""Mission 43: the Central Brain monitor reports what is stored, to the people who may see it.

One real production run (mock providers, throwaway database) is read back through the monitor: agents that ran, the
sources and records behind the script, routing with reason codes, provider requests, checks and the full lineage. The
other client sees none of it, a client principal gets no internal detail, and no answer contains a draft or a prompt.
"""

from __future__ import annotations

import base64
import json

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain import monitor as MON
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests import m43_automation_support as M
from brain_nexus.tests.m43_automation_support import C, err, ok

W = M.world("m43mon", 2)
A, B = W.clients
BR = f"{A}-one"
BASE = "/sandbox/v1/brain-monitor"
GUIDE = (b"# Bread dough hydration\nHydration of sourdough bread dough is the weight of water divided by the weight of flour; a "
         b"wetter dough bakes a more open crumb.\n")


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    mp = pytest.MonkeyPatch()
    root = tmp_path_factory.mktemp("m43mon")
    for k, v in {"BN_PRODUCTION_RUNS_DIR": root / "runs", "BN_MEDIA_STORE_DIR": root / "media",
                 "BN_PROVIDER_CONFIG": root / "absent.json"}.items():
        mp.setenv(k, str(v))
    with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
        S.onboard(client, W)
        nodes = S.seed(client, W)
        node = M.set_up(client, W, A, nodes, S.BAKING, S.SOURDOUGH, (
            ("Feed the sourdough starter", "Feed a sourdough starter with equal weights of flour and water; a regularly fed "
             "starter keeps the sourdough bread culture active for baking."),))["node"]
        # a second record comes from a registered source, so the lineage has a source and a collection run
        src = ok(client.post(f"{C}/{A}/knowledge-sources", headers=W.h(f"{A}:admin1"), json={"ai_use": "allowed",
            "node_id": node, "name": "Bakery handbook", "permission_basis": "client_supplied",
            "collector": "document_upload"}), 201)
        ok(client.post(f"{C}/{A}/knowledge-sources/{src['source_id']}/documents", headers=W.h(f"{A}:admin1"),
                       json={"filename": "guide.md", "content_base64": base64.b64encode(GUIDE).decode()}), 201)
        with db.scoped(A) as conn:
            iid = conn.execute(text("SELECT item_id FROM client_intelligence_items WHERE source_id=:s"),
                               {"s": src["source_id"]}).scalar()
        ok(client.post(f"{C}/{A}/client-intelligence/{iid}/review", headers=W.h(f"{A}:admin2"),
                       json={"decision": "approve", "note": "checked"}))
        run = ok(client.post("/sandbox/v1/production/runs", headers=W.h(f"{BR}:editor", idem=True), json={
            "brand_id": BR, "pipeline": "shorts", "topic": "sourdough bread baking", "topic_source": "knowledge"}), 202)
        assert run["run_status"] == "AWAITING_APPROVAL", [(s["key"], s["status"], s["reason"]) for s in run["stages"]]
        client.run, client.source = run, src["source_id"]
        yield client
    mp.undo()


def get(c, path: str, key: str = "padmin1", code: int = 200, **params):
    r = c.get(f"{BASE}{path}", headers=W.h(key), params=params)
    assert r.status_code == code, r.text
    return r.json()


def stored(db, run_id: str) -> tuple[dict, str]:
    with db.scoped(A, BR) as conn:
        gen = conn.execute(text("SELECT result->'state'->'run'->>'execution_id' FROM brain_executions WHERE execution_id=:e"),
                           {"e": run_id}).scalar()
        row = conn.execute(text("SELECT result, steps FROM brain_executions WHERE execution_id=:e"), {"e": gen}).mappings().one()
    return dict(row), gen


def test_agents_that_ran_are_told_from_agents_that_could(c, db):
    o = get(c, "/overview", tenant_id=A)
    with db.scoped(A) as conn:
        ran = {r[0] for r in conn.execute(text("SELECT DISTINCT role_id FROM brain_execution_events WHERE kind='step' AND"
                                               " role_id IS NOT NULL AND tenant_id=:t"), {"t": A})}
        n = conn.execute(text("SELECT count(*) FROM brain_executions WHERE tenant_id=:t"), {"t": A}).scalar()
    active = {a["role_id"] for a in o["agents"] if a["recently_active"]}
    assert ran and active == ran and o["counts"]["recently_active"] == len(ran)
    assert o["counts"]["registered"] == 65 > o["counts"]["executable"] >= len(ran)
    assert o["counts"]["executions"] == n
    by = {a["role_id"]: a for a in o["agents"]}
    assert "W09" in by["A15"]["ran_in"] and by["A15"]["last_active_at"]
    idle = next(a for a in o["agents"] if not a["recently_active"])
    assert (idle["steps"], idle["last_active_at"], idle["ran_in"]) == (0, None, [])
    assert next(w for w in o["workflows"] if w["workflow_id"] == "W09")["executions"] == 1
    # the other client did nothing, and an administrator without a client sees at least this client's work
    assert get(c, "/overview", tenant_id=B)["counts"]["recently_active"] == 0
    assert get(c, "/overview")["counts"]["executions"] >= n


def test_a_run_is_explained_from_its_records(c, db):
    rid = c.run["run_id"]
    x = get(c, f"/executions/{rid}", tenant_id=A)
    assert x["execution"]["kind"] == "production_run" and x["execution"]["state"] == "waiting_approval"
    assert {f["relation"] for f in x["family"]} == {"this", "generation", "delegated"}
    assert x["decision"]["workflow_id"] == "W09" and "scored" in x["decision"]["topic_reason"]
    assert "NO_CANDIDATE_SIGNAL" in x["decision"]["reason_codes"]
    assert any(k["usage"] == "cited" and k["level"] == "client" for k in x["knowledge"])
    src = next(s for s in x["sources"] if s["source_ref"] == c.source)
    assert (src["label"], src["items"], src["permission_basis"]) == ("Bakery handbook", 1, "client_supplied")
    r = next(r for r in x["routing"] if (r["workflow_id"], r["capability_id"]) == ("W09", "C021"))
    assert r["authorized"] and r["selected_because"] and r["status"] == "DRAFT" and all(j["reason"] for j in r["rejected"])
    assert x["providers"] and all(p["synthetic"] and p["provider_id"] == "mock" for p in x["providers"])
    assert {"stage:15", "stage:9"} <= {k["id"] for k in x["checks"]} and x["memory"]["written"]
    assert x["costs_visible"] is True


def test_no_answer_contains_a_draft_an_output_or_a_prompt(c, db):
    row, gen = stored(db, c.run["run_id"])
    draft = row["result"]["payload"]
    sentence = next(line for line in draft.splitlines() if len(line) > 40)
    for path in (f"/executions/{c.run['run_id']}", f"/executions/{gen}", f"/executions/{gen}/lineage", "/executions"):
        body = json.dumps(get(c, path, tenant_id=A), ensure_ascii=False)
        assert sentence not in body and '"output"' not in body and '"payload"' not in body, path
        for s in row["steps"]:
            for k in ("sentences", "srt", "description"):
                assert f'"{k}"' not in body, (path, s["capability_id"], k)


def test_lineage_runs_from_source_to_learning_and_says_what_is_missing(c, db):
    rid = c.run["run_id"]
    _, gen = stored(db, rid)
    g = get(c, f"/executions/{rid}/lineage", tenant_id=A)
    n = {x["id"]: x for x in g["nodes"]}
    assert [x["id"] for x in g["nodes"]] == [k for k, _ in MON.LINEAGE] and len(g["edges"]) == 11
    assert c.source in {e["id"] for e in n["source"]["evidence"]}
    assert "collection_run" in {e["type"] for e in n["research"]["evidence"]}
    assert n["knowledge"]["count"] and "cited" in n["retrieval"]["summary"]
    assert n["production"]["state"] == "completed" and n["approval"]["state"] == "waiting_approval"
    # nothing is published or measured, and the page says so instead of showing zero or success
    assert (n["publication"]["recorded"], n["publication"]["state"]) == (False, None)
    assert n["performance"]["summary"] == "Performance is not reported."
    assert {"publication", "performance"} <= set(g["missing"])
    # the delegated execution leads to the same lineage
    assert get(c, f"/executions/{gen}/lineage", tenant_id=A)["root_execution_id"] == rid

    aid = n["approval"]["evidence"][-1]["id"]
    item = next(a for a in ok(c.get("/sandbox/v1/approvals", headers=W.h(f"{BR}:approver")))["items"] if a["approval_id"] == aid)
    ok(c.post(f"/sandbox/v1/approvals/{aid}/decision", headers=W.h(f"{BR}:approver", idem=True),
              json={"decision": "approve", "asset_hash": item["asset_hash"], "note": "independent review"}))
    after = {x["id"]: x for x in get(c, f"/executions/{rid}/lineage", tenant_id=A)["nodes"]}
    assert after["approval"]["state"] == "completed" and after["publication"]["state"] is None


def test_everybody_sees_only_their_own_work(c, db):
    rid = c.run["run_id"]
    for path in (f"/executions/{rid}", f"/executions/{rid}/lineage"):
        err(c.get(BASE + path, headers=W.h(f"{B}:admin1")), 404, "NOT_FOUND")
        err(c.get(BASE + path, headers=W.h(f"{B}:admin1"), params={"tenant_id": A}), 403, "SCOPE_DENIED")
        err(c.get(BASE + path, headers=W.h(f"{A}-two:editor")), 404, "NOT_FOUND")  # another brand of the same client
        err(c.get(BASE + path, headers=W.h("padmin1")), 422, "CLIENT_REQUIRED")  # an administrator names the client
        assert c.get(BASE + path).status_code == 401
    assert get(c, "/executions", f"{B}:admin1")["items"] == []
    assert {e["tenant_id"] for e in get(c, "/executions", f"{A}:admin1")["items"]} == {A}
    err(c.get(f"{BASE}/overview", headers=W.h(f"{A}:viewer")), 403, "FORBIDDEN")
    # a client principal gets the story of its own content without internal routing, agents or providers
    v = get(c, f"/executions/{rid}", f"{A}:viewer")
    assert v["detail_level"] == "client" and v["routing"] == v["providers"] == v["context"] == []
    assert {k["role_id"] for k in v["knowledge"]} == {None} and "provider" not in v["decision"]["summary"]
    assert v["costs_visible"] is False
    err(c.get(f"{BASE}/executions", headers=W.h(f"{A}:viewer"), params={"role_id": "A15"}), 403, "FORBIDDEN")
    # every read by an administrator is in the operator's audit chain
    with db.scoped(S.OP) as conn:
        kinds = {r[0] for r in conn.execute(text("SELECT DISTINCT event->'envelope'->>'event_type' FROM audit_log WHERE"
                                                 " tenant_id=:t"), {"t": S.OP})}
    assert {"platform.brain_monitor.execution", "platform.brain_monitor.lineage", "platform.brain_monitor.overview"} <= kinds


def test_filters(c):
    items = get(c, "/executions", tenant_id=A, workflow_id="W09")["items"]
    assert [i["workflow_id"] for i in items] == ["W09"]
    assert get(c, "/executions", tenant_id=A, role_id="A15")["items"][0]["workflow_id"] == "W09"
    page = get(c, "/executions", tenant_id=A, limit=1)
    assert len(page["items"]) == 1 and page["more"] is True
    err(c.get(f"{BASE}/executions", headers=W.h("padmin1"), params={"tenant_id": A, "status": "GREAT"}), 422, "VALIDATION_FAILED")
    err(c.get(f"{BASE}/executions/not-an-id", headers=W.h("padmin1"), params={"tenant_id": A}), 422, "VALIDATION_FAILED")


def test_the_team_sees_the_focused_tasks_it_can_start(c):
    items = ok(c.get(f"{BASE}/tasks", headers=W.h(f"{A}-one:editor")))["items"]
    hook = next(t for t in items if t["format"] == "opening_hook")
    assert (hook["workflow_id"], hook["start"], hook["platforms"]) == ("W12", "objective", ["whatsapp"])
    assert next(t for t in items if t["format"] == "sitemap")["prefix"] == "seo-diagnostics"
    err(c.get(f"{BASE}/tasks", headers=W.h(f"{A}:viewer")), 403, "FORBIDDEN")


def test_every_stored_execution_status_has_a_state():
    from brain_nexus.agents.central_brain.contracts import ExecutionStatus

    assert {s.value for s in ExecutionStatus} == set(MON.EXEC_STATE)


def test_work_the_platform_starts_itself_shows_its_workflow_not_ids():
    row = {"brand_id": "b-one", "workflow_name": "Live signals"}
    assert MON._topic({**row, "topic": "monitor signals brand b-one"}) == "Live signals"
    assert MON._topic({**row, "topic": "schedule entry f079940a-f89d-4d31-b8c7-5464c0c9413b"}) == "Live signals"
    assert MON._topic({**row, "topic": "Bread dough hydration"}) == "Bread dough hydration"
    assert MON._topic({**row, "topic": None}) is None
