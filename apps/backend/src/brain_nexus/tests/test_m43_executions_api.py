"""Mission 43: execution history and visual execution graphs over the API (DB-backed; ``./dev.sh test backend``).

Real mock-mode production runs and inserted automation rows are read back as graphs. Covers: states from stored rows,
the step inspector, the agents and knowledge of the Central Brain, history filters and paging, links between an
automation run, its production run and the content item, and the isolation of clients, brands and client viewers.
"""

from __future__ import annotations

import json
import re
import secrets
import uuid
from datetime import date, timedelta
from graphlib import TopologicalSorter

import pytest
from sqlalchemy import text

from brain_nexus.media import generation as gen
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1, T2
from brain_nexus.tests.m44_support import drop_m44_rows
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
    "owner": {"actor_id": "m43x-owner", "roles": ["tenant_admin", "publisher", "brand_editor"], "tenant_id": T1, "brand_id": BA},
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
    if code == 200:
        assert not (bad := wrong_times(r.json())), (path, bad[:5])
    if code == 200 and path.endswith("/graph"):
        sound(r.json())
    return r.json()


def wrong_times(x, at: str = "$") -> list[str]:
    """The rule of the page (``contracts/validate.ts``): one form for every time, else it shows nothing of the answer."""
    if isinstance(x, list):
        return [b for i, v in enumerate(x) for b in wrong_times(v, f"{at}[{i}]")]
    if not isinstance(x, dict):
        return []
    here = [f"{at}.{k}={v}" for k, v in x.items() if re.search(r"(_at|_until)$", k) and v is not None
            and not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", str(v))]
    return here + [b for k, v in x.items() for b in wrong_times(v, f"{at}.{k}")]


def sound(g: dict) -> None:
    """The page draws no order with a fault (Mission 45, ``orderFault``), so none of the real graphs may have one."""
    ids = [n["id"] for n in g["nodes"]]
    assert len(set(ids)) == len(ids), ids
    TopologicalSorter({i: {e["source"] for e in g["edges"] if e["target"] == i} for i in ids}).prepare()  # refuses a circle
    assert {x for e in g["edges"] for x in (e["source"], e["target"])} <= set(ids)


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
    assert p["content_id"] == g["content_id"] == f"ar-{runs['linked']}"  # one item, whichever run opens it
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


def test_the_cockpit_does_not_count_a_piece_that_waits_for_a_decision_as_running(env, runs):
    r = env.get("/sandbox/v1/cockpit/snapshot", headers={"Authorization": f"Bearer {TOK['a']}"})
    assert r.status_code == 200, r.text[:600]
    m = next(x for x in r.json()["measures"] if x["measure_id"] == "executions_by_workflow_status")
    count = {}
    for x in m["breakdown"]:
        count[x["status"]] = count.get(x["status"], 0) + x["count"]
    assert "RUNNING" not in count and count["AWAITING_APPROVAL"] >= 2, count  # the two productions of this brand wait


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


# ---- Mission 44: the records a real run writes (orders, meter rows, files), read back by the dashboards --------------
ART, VOICE, FINAL = "e1" * 32, "e2" * 32, "e3" * 32


def api(c, who, path, code=200, **params):
    r = c.get(f"/sandbox/v1/{path}", headers={"Authorization": f"Bearer {TOK[who]}"}, params=params)
    assert r.status_code == code, (path, r.status_code, r.text[:500])
    return r.json()


@pytest.fixture(scope="module")
def paid(env, runs, db, admin_engine):
    run = runs["a"]
    for sha, need, role, prov in ((ART, "art:hero", "artwork", "openai"), (VOICE, "say:u01", "narration", "elevenlabs")):
        item = gen.Item(need, role, None, True, prov, "READY", request_key=f"gen:{role}:{run}:{need}",
                        route={"engine": prov, "reasons": ["chosen in the settings"], "passed_over": []})
        gen.link(db, T1, BA, item, execution_id=run, brief_id="brief-m44d", ordered_by="m43x-a")
        item.asset_sha256 = sha
        gen.link(db, T1, BA, item, execution_id=run, brief_id="brief-m44d", ordered_by="m43x-a")
    with admin_engine.begin() as c:
        for need, role, prov, kind, est, cost in (
                ("art:hero", "artwork", "openai", "RESERVED", 40_000, None), ("art:hero", "artwork", "openai", "SETTLED", 40_000, 38_000),
                ("say:u01", "narration", "elevenlabs", "RESERVED", 9_000, None)):
            c.execute(text(
                "INSERT INTO staging_usage_records (tenant_id, brand_id, provider_id, model_id, purpose, run_id, request_key,"
                " kind, estimate_microcredits, cost_microcredits, cost_status, actor_id, synthetic) VALUES (:t, :b, :p, 'model-1',"
                " 'staging_evaluation', 'gen-brief-m44d', :k, :kind, :e, :c, :cs, 'x', false)"),
                {"t": T1, "b": BA, "p": prov, "k": f"gen:{role}:{run}:{need}", "kind": kind, "e": est, "c": cost,
                 "cs": "KNOWN" if cost is not None else None})
        for sha, mime, role, src, syn, made in (
                (ART, "image/png", "provider_artwork_image", "provider_generated", False, []),
                (VOICE, "audio/mpeg", "provider_narration", "provider_generated", False, []),
                (FINAL, "video/mp4", "video", "sandbox_rendered", False, [ART, "ref:script:x"])):
            c.execute(text(
                "INSERT INTO media_assets (asset_id, tenant_id, brand_id, sha256, backend, storage_key, mime_type, byte_size,"
                " label, source, license_status, synthetic, asset_role, provenance, rights_status, retention_days, expires_at,"
                " registered_by, registered_human) VALUES (:i, :t, :b, :s, 'local', :s, :m, 10, 'm44d file', :src, 'PENDING',"
                " :syn, :r, CAST(:p AS jsonb), 'BLOCKED', 30, now() + interval '30 days', 'x', true)"),
                {"i": uuid.uuid4(), "t": T1, "b": BA, "s": sha, "m": mime, "src": src, "syn": syn, "r": role,
                 "p": json.dumps({"source": src, "license_status": "PENDING", "synthetic": syn, "recorded_by": "x",
                                  "provider_id": "openai", "request_id": "r-1", "derived_from": made})})
    yield run
    drop_m44_rows(admin_engine)


def test_the_canvas_shows_orders_costs_and_their_files(env, paid):
    team = get(env, "a", f"/production/{paid}/graph")  # the team sees what was ordered, only the owner what it cost
    assert team["costs_visible"] is False and team["totals"]["real_requests"] == 2
    assert team["totals"]["cost_microcredits"] is None and "38000" not in json.dumps(team)
    assert "38000" not in json.dumps(get(env, "a", f"/production/{paid}/nodes/q-0"))
    g = get(env, "owner", f"/production/{paid}/graph")
    n = {x["id"]: x for x in g["nodes"]}
    assert n["image_generation"]["cost_microcredits"] == 38_000 and n["image_generation"]["origin"] == "real"
    assert n["q-1"]["state"] == "running" and n["q-1"]["cost_microcredits"] is None
    assert g["totals"]["real_requests"] == 2 and g["totals"]["cost_microcredits"] == 38_000
    assert g["totals"]["reserved_microcredits"] == 9_000 and g["totals"]["without_cost"] == 1
    d = get(env, "a", f"/production/{paid}/nodes/q-0")
    assert d["requests"][0]["reasons"] == ["chosen in the settings"]
    file, = d["media"]
    assert (file["sha256"], file["synthetic"], file["in_content"]) == (ART, False, False)
    assert file["media_status"]["origin"] == "REAL_AI_GENERATED" and file["media_status"]["release"] == "NOT_APPROVED"
    assert [r["provider"] for r in get(env, "a", f"/production/{paid}/nodes/voiceover")["requests"]] == ["elevenlabs"]


def test_a_client_viewer_sees_no_provider_and_no_money(env, paid):
    g = get(env, "viewer", f"/production/{paid}/graph")
    assert g["totals"] is None and not any(n["id"].startswith("q-") for n in g["nodes"])
    assert all(n["made_with"] is None and n["cost_microcredits"] is None for n in g["nodes"])
    get(env, "viewer", f"/production/{paid}/nodes/q-0", code=404)
    for who in ("b", "b_viewer", "a2"):
        get(env, who, f"/production/{paid}/graph", code=404)


def test_the_content_item_lists_what_was_ordered(env, paid):
    d = api(env, "owner", f"content/items/pr-{paid}")
    assert [(m["provider"], m["cost_microcredits"]) for m in d["costs"]["media"]] == [("openai", 38_000), ("elevenlabs", None)]
    assert d["assets"] and all(a["media_status"]["origin"] for a in d["assets"])
    assert api(env, "viewer", f"content/items/pr-{paid}")["costs"] is None


def test_the_library_labels_a_file_by_what_it_was_made_from(env, paid):
    items = {i["sha256"]: i for i in api(env, "a", "media/library", brand_id=BA, q="m44d")["items"]}
    assert {items[x]["media_status"]["origin"] for x in (ART, FINAL)} == {"REAL_AI_GENERATED"}
    d = api(env, "a", f"media/library/assets/{ART}", brand_id=BA)
    assert d["made_by"] == {"kind": "production", "id": paid}


def test_an_approval_has_the_title_of_its_content_and_working_steps_can_be_hidden(env, runs, paid):
    title_of = f"ar-{runs['linked']}"  # the copy of the run that the automation started is the newer one
    page = api(env, "a", "approvals", limit=100, order="newest")
    mine = [i for i in page["items"] if (i["about"] or {}).get("content_id") == title_of]
    assert len(mine) == 1 and mine[0]["group"] == "content"
    title = api(env, "a", f"content/items/{title_of}")["title"]
    assert mine[0]["display_title"] == title and mine[0]["about"]["format_label"] and "brain:" not in mine[0]["display_title"]
    assert page["counts"]["pending"] == sum(1 for i in page["items"] if i["decision"] == "PENDING")
    hidden = api(env, "a", "approvals", limit=100, hide_working_steps="true")
    assert {i["group"] for i in hidden["items"]} <= {"content", "draft"}
    assert hidden["counts"]["working_steps"] == sum(1 for i in page["items"] if i["group"] == "working_step")
    assert not any((i["about"] or {}).get("content_id") == title_of for i in api(env, "b", "approvals", limit=100)["items"])


def test_the_run_of_an_edited_piece_opens_with_times_stored_in_the_older_form(env, runs, admin_engine):
    """What an edit wrote before the correction: the last stages end at a time with an offset and six digits."""
    old, rid = "2026-12-27T00:49:15.371263+00:00", uuid.uuid4()
    with admin_engine.begin() as conn:
        res = conn.execute(text("SELECT result FROM brain_executions WHERE execution_id=:e"), {"e": runs["a"]}).scalar_one()
        for s in res["stages"]:
            if s["index"] >= 16:
                s.update(status="HELD", reason="PIECE_EDITED: a person edited this piece; version 2 replaces it", finished_at=old)
        res.update(run_status="REJECTED", waiting_for=None)
        conn.execute(text(
            "INSERT INTO brain_executions SELECT (jsonb_populate_record(e, jsonb_build_object('execution_id', CAST(:n AS text),"
            " 'idempotency_key', CAST(:n AS text), 'approval_id', NULL, 'status', 'HELD', 'result', CAST(:r AS jsonb)))).*"
            " FROM brain_executions e WHERE execution_id=:e"), {"n": str(rid), "e": runs["a"], "r": json.dumps(res)})
    g = get(env, "a", f"/production/{rid}/graph")
    assert g["state"] == "cancelled" and by(g)["approval"]["finished_at"] == "2026-12-27T00:49:15.371Z"
    for node in ("approval", "scheduling"):
        assert get(env, "a", f"/production/{rid}/nodes/{node}")["finished_at"] == "2026-12-27T00:49:15.371Z"
