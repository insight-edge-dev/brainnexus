"""Mission 43: execution history and visual execution graphs over the API (DB-backed; ``./dev.sh test backend``).

Real mock-mode production runs and inserted automation rows are read back as graphs. Covers: states from stored rows,
the step inspector, the agents and knowledge of the Central Brain, history filters and paging, links between an
automation run, its production run and the content item, and the isolation of clients, brands and client viewers.
"""

from __future__ import annotations

import json
import secrets
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1, T2
from brain_nexus.workflows import execution_graph as eg

OP = "platform-operator"
BA, PA, BA2, PA2, BB, PB = "brand-m43x-a", "prop-m43x-a", "brand-m43x-a2", "prop-m43x-a2", "brand-m43x-b", "prop-m43x-b"
_SPECS: dict[str, dict] = {
    "a": {"actor_id": "m43x-a", "roles": ["publisher", "brand_editor"], "tenant_id": T1, "brand_id": BA},
    "a_all": {"actor_id": "m43x-a-all", "roles": ["publisher", "brand_editor"], "tenant_id": T1},
    "a2": {"actor_id": "m43x-a2", "roles": ["publisher", "brand_editor"], "tenant_id": T1, "brand_id": BA2},
    "viewer": {"actor_id": "m43x-viewer", "roles": ["client_viewer"], "tenant_id": T1},
    "b": {"actor_id": "m43x-b", "roles": ["publisher", "brand_editor"], "tenant_id": T2, "brand_id": BB},
    "b_viewer": {"actor_id": "m43x-b-viewer", "roles": ["client_viewer"], "tenant_id": T2},
    "padmin": {"actor_id": "m43x-padmin", "roles": ["platform_admin"], "tenant_id": OP},
}
TOK = {k: secrets.token_urlsafe(32) for k in _SPECS}
TABLE = {TOK[k]: {"brand_id": None, "property_id": None, "human": True, **v} for k, v in _SPECS.items()}
DEFINITION = {"nodes": [{"id": n, "type": t, "position": {"x": 10.0 * i, "y": 0.0}} for i, (n, t) in enumerate((
    ("t", "schedule_trigger"), ("r", "research"), ("cb", "central_brain"), ("s", "script_generation"),
    ("h", "human_approval"), ("p", "authorized_publication")))],
    "edges": [{"from": a, "to": b} for a, b in (("t", "r"), ("r", "cb"), ("cb", "s"), ("s", "h"), ("h", "p"))]}


def get(c, who: str, path: str, code: int = 200, **params) -> dict:
    r = c.get(f"/sandbox/v1/executions{path}", headers={"Authorization": f"Bearer {TOK[who]}"}, params=params)
    assert r.status_code == code, (path, r.status_code, r.text[:600])
    return r.json()


@pytest.fixture(scope="module")
def env(db, settings, admin_engine, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m43x-runs")))
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("m43x-media")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m43x-cfg") / "absent.json"))
    for t, b, p in ((T1, BA, PA), (T1, BA2, PA2), (T2, BB, PB)):
        inprocess.seed_brand(settings, db, tenant_id=t, brand_id=b, property_id=p)
    with inprocess.build_client(settings, db, TABLE) as c:
        yield c
    mp.undo()


@pytest.fixture(scope="module")
def runs(env, admin_engine):
    out = {}
    for who, brand, prop in (("a", BA, PA), ("b", BB, PB)):
        r = env.post("/sandbox/v1/production/runs", headers={
            "Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"m43x-{who}-{uuid.uuid4().hex[:8]}"}, json={
            "brand_id": brand, "property_id": prop, "pipeline": "whatsapp",
            "planned_date": (date.today() + timedelta(days=310)).isoformat()})
        assert r.status_code == 202 and r.json()["run_status"] == "AWAITING_APPROVAL", r.text[:800]
        out[who] = r.json()["run_id"]
    aid, linked, held = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with admin_engine.begin() as conn:
        conn.execute(text("INSERT INTO automations (automation_id, tenant_id, brand_id, name, template_id, status,"
                          " created_by) VALUES (:a, :t, :b, 'M43X daily 100% tips', 'whatsapp-daily-tip', 'active', 'x')"),
                     {"a": aid, "t": T1, "b": BA})
        conn.execute(text("INSERT INTO automation_versions (automation_id, version, tenant_id, definition,"
                          " definition_sha256, created_by) VALUES (:a, 1, :t, CAST(:d AS jsonb), :s, 'x')"),
                     {"a": aid, "t": T1, "d": json.dumps(DEFINITION), "s": "0" * 64})
        for rid, status, err in ((linked, "awaiting_approval", None), (held, "held", "CLIENT_SPEND_LIMIT_EXCEEDED")):
            conn.execute(text(
                "INSERT INTO automation_runs (run_id, tenant_id, brand_id, automation_id, automation_version, trigger,"
                " idempotency_key, status, error_code, created_by) VALUES (:r, :t, :b, :a, 1, 'schedule', :k, :s, :e, 'x')"),
                {"r": rid, "t": T1, "b": BA, "a": aid, "k": f"m43x-auto-{rid}", "s": status, "e": err})
        # a production run started by an automation carries the run in its idempotency key
        src = conn.execute(text("SELECT * FROM brain_executions WHERE execution_id=:e"), {"e": out["a"]}).mappings().one()
        prod = uuid.uuid4()
        conn.execute(text(
            "INSERT INTO brain_executions SELECT (jsonb_populate_record(e, jsonb_build_object('execution_id', CAST(:n AS text),"
            " 'idempotency_key', CAST(:k AS text), 'approval_id', NULL))).* FROM brain_executions e WHERE execution_id=:e"),
            {"n": str(prod), "k": f"production-b9c:automation:{linked}", "e": src["execution_id"]})
    out.update(automation=str(aid), linked=str(linked), held=str(held), linked_prod=str(prod))
    return out


def by(g: dict) -> dict[str, dict]:
    return {n["id"]: n for n in g["nodes"]}


def test_a_production_run_is_a_graph_of_its_stored_stages_agents_and_knowledge(env, runs):
    g = get(env, "a", f"/production/{runs['a']}/graph")
    n = by(g)
    assert g["state"] == "waiting_approval" and g["moving"] is False and g["stalled"] is False
    assert n["research"]["state"] == "completed" and n["approval"]["state"] == "waiting_approval"
    assert "running" not in {x["state"] for x in g["nodes"]}
    agents = [x for x in g["nodes"] if (x["group"] or "").startswith("Agents")]
    assert len(agents) >= 3 and all(a["state"] in eg.STATES for a in agents)
    ids = set(n)
    assert all(e["source"] in ids and e["target"] in ids for e in g["edges"])
    assert g["timeline"] and [e["at"] for e in g["timeline"]] == sorted(e["at"] for e in g["timeline"])
    assert {e["node"] for e in g["timeline"]} <= ids
    assert g["origin"] == "simulated" and g["content_id"] == f"pr-{runs['a']}"
    assert get(env, "a", f"/production/{runs['a']}/graph")["revision"] == g["revision"]
    kids = [x["child"] for x in g["nodes"] if x["child"]]
    for k in kids[:2]:
        w = get(env, "a", f"/{k['kind']}/{k['id']}/graph")
        assert w["parent"] == {"kind": "production", "id": runs["a"]} and w["nodes"]


def test_the_inspector_explains_a_step(env, runs):
    g = get(env, "a", f"/production/{runs['a']}/graph")
    ev = get(env, "a", f"/production/{runs['a']}/nodes/evaluation")
    assert ev["purpose"] and ev["component"] and ev["facts"] and ev["history"] and ev["finished_at"]
    ap = get(env, "a", f"/production/{runs['a']}/nodes/approval")
    assert ap["approval"]["decision"] == "PENDING"
    agent = next(x for x in g["nodes"] if (x["group"] or "").startswith("Agents") and x["state"] == "completed")
    a = get(env, "a", f"/production/{runs['a']}/nodes/{agent['id']}")
    assert a["agents"][0]["role"] and a["agents"][0]["capability_id"] and a["decision"]["selected_because"]
    with_media = [x for x in g["nodes"] if x["assets"]]
    assert with_media
    m = get(env, "a", f"/production/{runs['a']}/nodes/{with_media[0]['id']}")
    assert len(m["media"]) == with_media[0]["assets"]
    get(env, "a", f"/production/{runs['a']}/nodes/nope", 404)


def test_an_automation_run_links_to_its_production_while_it_waits(env, runs):
    g = get(env, "a", f"/automation/{runs['linked']}/graph")
    s = {k: v["state"] for k, v in by(g).items()}
    assert s == {"t": "completed", "r": "completed", "cb": "completed", "s": "completed", "h": "waiting_approval",
                 "p": "waiting_dependency"}, s
    assert by(g)["cb"]["position"] == {"x": 20.0, "y": 0.0}
    assert g["production_run_id"] == runs["linked_prod"] and g["content_id"] == f"ar-{runs['linked']}"
    steps = get(env, "a", f"/automation/{runs['linked']}/graph", view="steps")
    assert {"trigger", "research", "evaluation"} <= set(by(steps))
    n = get(env, "a", f"/automation/{runs['linked']}/nodes/cb")
    assert {x["id"] for x in n["stages"]} >= set(eg.NODE_STAGES["central_brain"])
    p = get(env, "a", f"/production/{runs['linked_prod']}/graph")
    assert p["parent"] == {"kind": "automation", "id": runs["linked"]}
    h = get(env, "a", f"/automation/{runs['held']}/graph")
    assert h["state"] == "held" and by(h)["r"]["state"] == "held" and by(h)["r"]["reason"]


def test_history_filters_search_and_pages(env, runs):
    rows = get(env, "a_all", "", brand_id=BA)["items"]
    assert {r["id"] for r in rows} >= {runs["a"], runs["linked"], runs["held"]}
    assert runs["linked_prod"] not in {r["id"] for r in rows}  # shown under its automation run
    assert all(r["origin"] == "simulated" and r["published_externally"] is False for r in rows)
    kids = get(env, "a_all", "", brand_id=BA, include_children=True)["items"]
    assert {r["kind"] for r in kids} == {"automation", "production", "workflow"}
    ids = lambda **q: {r["id"] for r in get(env, "a_all", "", brand_id=BA, **q)["items"]}  # noqa: E731
    assert ids(kind="automation") == {runs["linked"], runs["held"]} == ids(automation_id=runs["automation"])
    assert ids(state="held") == {runs["held"]} and ids(state="waiting_approval") == {runs["a"], runs["linked"]}
    assert ids(q="100% tips") == {runs["linked"], runs["held"]} and ids(q="100_ tips") == set()
    assert ids(since="2099-01-01T00:00:00Z") == set() == ids(until="2001-01-01T00:00:00Z")
    role = next(n for n in get(env, "a", f"/production/{runs['a']}/graph")["nodes"]
                if (n["group"] or "").startswith("Agents"))
    rid = get(env, "a", f"/production/{runs['a']}/nodes/{role['id']}")["agents"][0]["role_id"]
    agent_rows = get(env, "a_all", "", brand_id=BA, role_id=rid)["items"]
    assert agent_rows and {r["kind"] for r in agent_rows} <= {"workflow", "production"}
    seen, cur = [], None
    while True:
        page = get(env, "a_all", "", brand_id=BA, include_children=True, limit=2, **({"cursor": cur} if cur else {}))
        seen += [r["id"] for r in page["items"]]
        cur = page["next_cursor"]
        if not cur:
            break
    assert len(seen) == len(set(seen)) == len(kids)
    assert sum(x["count"] for x in page["counts"]) == len(kids)
    get(env, "a_all", "", 422, cursor="not-a-cursor")
    get(env, "a_all", "", 422, state="almost")


def test_the_state_words_of_the_history_are_those_of_the_graph(env, runs):
    for r in get(env, "a_all", "", brand_id=BA, include_children=True, limit=100)["items"]:
        assert get(env, "a_all", f"/{r['kind']}/{r['id']}/graph")["state"] == r["state"], r


def test_another_client_or_brand_gets_not_found(env, runs):
    for who in ("b", "b_viewer", "a2"):
        for kind, i in (("production", runs["a"]), ("automation", runs["linked"]), ("automation", runs["held"])):
            get(env, who, f"/{kind}/{i}/graph", 404)
            get(env, who, f"/{kind}/{i}/nodes/research", 404)
        mine = {r["id"] for r in get(env, who, "", include_children=True)["items"]}
        assert not mine & {runs["a"], runs["linked"], runs["held"], runs["linked_prod"]}
    get(env, "b", "", 403, tenant_id=T1)
    get(env, "a2", "", 403, brand_id=BA)
    get(env, "a", f"/production/{runs['b']}/graph", 404)
    get(env, "a", "/production/not-a-uuid/graph", 404)
    get(env, "a", f"/workflow/{runs['a']}/graph", 404)  # the kind is part of the address


def test_a_client_viewer_sees_progress_and_nothing_internal(env, runs):
    rows = get(env, "viewer", "", brand_id=BA, include_children=True)["items"]
    assert rows and {r["kind"] for r in rows} <= {"automation", "production"}
    assert all(r["correlation_id"] is None and r["error_code"] is None for r in rows)
    ops = get(env, "a", f"/production/{runs['a']}/graph")
    kid = next(n for n in ops["nodes"] if n["child"])["child"]["id"] if any(n["child"] for n in ops["nodes"]) else runs["a"]
    get(env, "viewer", f"/workflow/{kid}/graph", 404)
    for view in ("workflow", "steps"):
        g = get(env, "viewer", f"/automation/{runs['linked']}/graph", view=view)
        assert set(by(g)) == {"t", "r", "cb", "s", "h", "p"} and g["client_view"] is True and g["started_by"] is None
    p = get(env, "viewer", f"/production/{runs['a']}/graph")
    assert set(by(p)) == set(eg.STAGE_INFO)
    for k in ("evaluation", "script_generation", "agent_delegation", "approval"):
        d = get(env, "viewer", f"/production/{runs['a']}/nodes/{k}")
        for internal in ("component", "agents", "provider", "cost", "error_code", "decision", "tools", "evidence_ids",
                         "inputs", "outputs", "sources", "confidence", "gate"):
            assert d[internal] is None, (k, internal)
        assert d["facts"] == [] and d["checks"] == []


def test_a_platform_administrators_look_is_audited_once_not_for_every_poll(env, runs, db):
    def seen() -> int:
        with db.scoped(OP) as conn:
            return conn.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id=:t AND event::text LIKE :k"
                                     " AND event::text LIKE :r"),
                                {"t": OP, "k": "%platform.executions.viewed%", "r": f"%{runs['a']}%"}).scalar_one()

    get(env, "padmin", f"/production/{runs['a']}/graph", 422)  # the client must be named
    before = seen()
    for _ in range(3):
        assert get(env, "padmin", f"/production/{runs['a']}/graph", tenant_id=T1)["state"] == "waiting_approval"
    assert seen() == before + 1
    get(env, "padmin", f"/production/{runs['a']}/graph", 404, tenant_id=T2)
