"""Mission 44 (OP-12, OP-13): two brands of one client run on their own - schedules, settings, provider choices, knowledge
and budgets - and nobody of one brand reaches the other through any automation route. Throwaway database, mock providers."""

from __future__ import annotations

import json
import uuid
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain import topic_choice as TC
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests import m43_automation_support as A
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m43_provider_selection import drop_selections
from brain_nexus.workflows.automation import definition as D
from brain_nexus.workflows.automation.store import AutomationStore

W = S.world("m44tb", 2)
T, OTHER = W.clients
ONE, TWO = f"{T}-one", f"{T}-two"
AU, CL = A.AU, "/sandbox/v1/clients"
OPTIONS = "/sandbox/v1/provider-options"


@pytest.fixture(scope="module")
def c(db, settings, admin_engine, tmp_path_factory):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    mp = pytest.MonkeyPatch()
    for k, v in {"BN_PRODUCTION_RUNS_DIR": "runs", "BN_MEDIA_STORE_DIR": "media", "BN_PROVIDER_CONFIG": "absent.json",
                 "BN_PROVIDER_PIPELINES": "none.json"}.items():
        mp.setenv(k, str(tmp_path_factory.mktemp("m44tb") / v))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
        S.onboard(client, W)
        client.nodes = S.seed(client, W)
        client.auto = {b: automation(client, b, topic) for b, topic in ((ONE, "Bread for beginners"), (TWO, "Home workouts"))}
        yield client
    mp.undo()
    drop_m44_rows(admin_engine)
    drop_selections(admin_engine)


def automation(c, brand: str, topic: str, **settings) -> str:
    ed, admin = W.h(f"{brand}:editor"), W.h(f"{T}:approver")
    d = D.template_definition("whatsapp_educational", topic_hint=topic, **settings)
    aid = A.ok(c.post(AU, headers=ed, json={"brand_id": brand, "name": f"{topic} {uuid.uuid4().hex[:5]}",
                                            "template_id": "whatsapp_educational", "definition": d}), 201)["automation_id"]
    v = A.ok(c.post(f"{AU}/{aid}/versions/1/validate", headers=ed))
    assert v["valid"], v["issues"]
    ap = A.ok(c.post(f"{AU}/{aid}/versions/1/approve", headers=admin, json={"note": "independent review"}))
    A.ok(c.post(f"{AU}/{aid}/status", headers=ed, json={"status": "active", "expected_version": ap["version"]}))
    return aid


def schedule(c, brand: str, times: list[str], tz: str) -> dict:
    return A.ok(c.post(f"{AU}/{c.auto[brand]}/schedules", headers=W.h(f"{brand}:editor"), json={
        "kind": "daily", "spec": {"times": times}, "timezone": tz, "missed_policy": "skip"}), 201)


def store(c) -> AutomationStore:
    svc = c.app.state.sandbox
    return AutomationStore(svc.db, svc.settings)


def patch_brand(c, brand: str, settings: dict) -> None:
    cur = A.ok(c.get(f"{CL}/{T}/brands/{brand}", headers=W.h(f"{T}:admin1")))
    A.ok(c.patch(f"{CL}/{T}/brands/{brand}", headers=W.h(f"{T}:admin1"),
                 json={"expected_version": cur["version"], "settings": settings}))


def done(_p):
    return nullcontext(lambda p, plan, run: {"run_status": "AWAITING_APPROVAL", "run_id": None})


def test_schedules_and_budgets_are_each_brands_own(c):
    s1, s2 = schedule(c, ONE, ["09:00"], "Asia/Kolkata"), schedule(c, TWO, ["18:30"], "Europe/Berlin")
    assert (s1["timezone"], s2["timezone"]) == ("Asia/Kolkata", "Europe/Berlin") and s1["next_run_at"] != s2["next_run_at"]
    for s, brand in ((s1, ONE), (s2, TWO)):
        assert s["brand_id"] == brand
    # the budget of brand one is used up: brand one is refused, brand two keeps running
    ceiling = A.ok(c.get(f"{AU}/{c.auto[ONE]}/budget", headers=W.h(f"{ONE}:editor")))["ceiling_microcredits"]
    patch_brand(c, ONE, {"monthly_budget_microcredits": ceiling - 1})
    b1 = A.ok(c.get(f"{AU}/{c.auto[ONE]}/budget", headers=W.h(f"{ONE}:editor")))
    b2 = A.ok(c.get(f"{AU}/{c.auto[TWO]}/budget", headers=W.h(f"{TWO}:editor")))
    assert b1["refusal_code"] == "BRAND_BUDGET_EXCEEDED" and b2["fits"] is True, (b1, b2)
    st, out = store(c), {}
    for s in (s1, s2):
        slot = datetime.fromisoformat(s["next_run_at"].replace("Z", "+00:00")).astimezone(UTC)
        out[s["brand_id"]] = st.fire(T, s["schedule_id"], slot, now=slot + timedelta(minutes=1), executor_factory=done)
    assert (out[ONE]["outcome"], out[ONE]["reason"]) == ("skipped", "BRAND_BUDGET_EXCEEDED"), out
    assert out[TWO]["outcome"] != "skipped" and out[TWO]["run_id"], out
    # brand one spent nothing and brand two's run is on brand two's account only
    assert next(x for x in b1["checks"] if x["scope"] == "brand")["reserved"] == 0
    patch_brand(c, ONE, {"monthly_budget_microcredits": 100 * ceiling})
    assert A.ok(c.get(f"{AU}/{c.auto[ONE]}/budget", headers=W.h(f"{ONE}:editor")))["fits"] is True
    # pausing one brand's schedule leaves the other one alone; a takeover holds one brand
    cur = A.ok(c.get(f"{AU}/schedules/{s1['schedule_id']}", headers=W.h(f"{ONE}:editor")))["schedule"]
    A.ok(c.post(f"{AU}/schedules/{s1['schedule_id']}/status", headers=W.h(f"{ONE}:editor"),
                json={"status": "paused", "expected_version": cur["version"]}))
    taken = A.ok(c.post(f"{AU}/takeovers/{ONE}/take", headers=W.h(f"{ONE}:editor"), json={"reason": "a person takes over"}))
    assert A.ok(c.get(f"{AU}/takeovers/{TWO}", headers=W.h(f"{TWO}:editor")))["fence"] != taken["fence"]
    assert A.ok(c.get(f"{AU}/schedules/{s2['schedule_id']}", headers=W.h(f"{TWO}:editor")))["schedule"]["status"] == "active"
    A.ok(c.post(f"{AU}/takeovers/{ONE}/release", headers=W.h(f"{ONE}:editor"), json={"expected_fence": taken["fence"]}))
    c.sched = {ONE: s1["schedule_id"], TWO: s2["schedule_id"]}
    c.run_two = out[TWO]["run_id"]


def test_no_automation_route_lets_one_brand_reach_the_other(c, db):
    """Every route with an id is tried with the ids of brand two: by an editor of brand one, and by the other client."""
    ids = {"automation_id": c.auto[TWO], "schedule_id": c.sched[TWO], "run_id": c.run_two, "version": "1", "brand_id": TWO}
    bodies = {"versions": {"definition": D.template_definition("whatsapp_educational", topic_hint="Taken over"),
                           "expected_latest_version": 1},
              "status": {"status": "paused", "expected_version": 1}, "approve": {"note": "not mine"},
              "restore": {"expected_latest_version": 1}, "schedules": {"kind": "daily", "spec": {"times": ["10:00"]},
                                                                       "timezone": "UTC"},
              "{schedule_id}": {"timezone": "UTC", "expected_version": 1}, "runs": {"trigger": "manual"},
              "clone": {"name": "not mine"}, "cancel": {"reason": "not mine"},
              "take": {"reason": "not mine"}, "take-over": {"reason": "not mine"}, "release": {"expected_fence": 0}}
    routes = [(m, r.path) for r in c.app.routes if getattr(r, "path", "").startswith(AU) and "{" in r.path
              for m in sorted(r.methods - {"HEAD", "OPTIONS"})]
    if not routes:  # the routers are included lazily: the contract lists every path
        routes = [(m.upper(), p) for p, ops in c.app.openapi()["paths"].items() if p.startswith(AU) and "{" in p for m in ops
                  if m in ("get", "post", "patch", "put", "delete")]
    assert len(routes) >= 18, routes
    before = _state(db)
    assert any(x[0] == str(c.run_two) for x in before)
    open_ = []
    for who in (f"{ONE}:editor", f"{ONE}:viewer", f"{OTHER}-one:editor", f"{OTHER}:admin1"):
        for method, path in routes:
            url = path.format(**ids)
            body = bodies.get(path.rsplit("/", 1)[-1]) if method != "GET" else None
            q = {"base": 1, "other": 1} if path.endswith("/compare") else None
            r = c.request(method, url, headers=W.h(who, idem=True), json=body, params=q)
            if r.status_code not in (403, 404):
                open_.append((who.split("-")[-1], method, path, r.status_code, r.text[:160]))
    assert open_ == []
    assert _state(db) == before
    lists = A.ok(c.get(AU, headers=W.h(f"{ONE}:editor")))
    assert {x["brand_id"] for x in lists["items"]} == {ONE}


def _state(db) -> list:
    with db.scoped(T) as conn:
        runs = conn.execute(text("SELECT run_id::text, status, detail::text FROM automation_runs WHERE brand_id=:b ORDER BY run_id"), {"b": TWO}).all()
        return [*map(tuple, runs), *(tuple(conn.execute(text(f"SELECT count(*), max(updated_at)::text FROM {t} WHERE brand_id=:b"),  # noqa: S608
                                                        {"b": TWO}).one()) for t in ("automations", "automation_schedules"))]


def test_knowledge_and_history_are_each_brands_own(c, db, settings):
    for brand, niche, title, content in (
            (ONE, S.SOURDOUGH, "Feed the sourdough starter", "Feed a sourdough starter with flour and water before baking."),
            (TWO, S.HOME_WORKOUTS, "Warm up before squats", "Warm up for five minutes before squats in a home workout.")):
        node = c.nodes[niche]["node_id"]
        A.ok(c.post(f"{A.P}/clients/{T}/taxonomy", headers=W.h("padmin1"), json={"node_id": node}), 201)
        A.ok(c.put(f"{CL}/{T}/brands/{brand}/niches", headers=W.h(f"{T}:admin1"),
                   json={"node_ids": [node], "primary_node_id": node}))
        A.ok(c.post(f"{CL}/{T}/brands/{brand}/knowledge-grants", headers=W.h(f"{T}:admin1"),
                    json={"node_id": node, "reason": "its own notes"}), 201)
        iid = A.ok(c.post(f"{CL}/{T}/client-intelligence", headers=W.h(f"{T}:admin1"), json={"ai_use": "allowed",
            "title": title, "content": content, "node_id": node, "source_label": "synthetic notes", "synthetic": True}), 201)["item_id"]
        A.ok(c.post(f"{CL}/{T}/client-intelligence/{iid}/review", headers=W.h(f"{T}:admin2"),
                    json={"decision": "approve", "note": "checked"}))
    got = {b: TC.choose(db, settings, W.p(f"{b}:editor"), T, b, theme, "whatsapp") for b, theme in (
        (ONE, "warm up before baking"), (TWO, "warm up before baking"))}
    # the approved knowledge of the platform on a niche is there for every client in it; the notes of a client are not
    notes = {b: [x["topic"] for x in g["candidates"] if x["level"] != "shared"] for b, g in got.items()}
    assert notes == {ONE: ["Feed the sourdough starter"], TWO: ["Warm up before squats"]}, got


def test_provider_choices_are_each_brands_own(c):
    A.ok(c.post("/sandbox/v1/platform/provider-selections", headers=W.h("padmin1"), json={
        "name": "M44 two brands", "tenant_id": T, "reason": "options for this client",
        "selection": {"narration": "elevenlabs", "client_may": {"quality": ["economy", "premium"]}}}), 201)
    put = lambda who, brand, q, v: c.put(OPTIONS, headers=W.h(who), params={"brand_id": brand},  # noqa: E731
                                         json={"choice": {"quality": q}, "expected_version": v})
    A.ok(put(f"{T}:admin1", ONE, "economy", 0))
    see = lambda b: A.ok(c.get(OPTIONS, headers=W.h(f"{b}:editor")))["settings"][0]  # noqa: E731
    assert (see(ONE)["in_use"], see(TWO)["in_use"], see(TWO)["chosen"]) == ("economy", "premium", None)
    assert c.get(OPTIONS, headers=W.h(f"{ONE}:editor"), params={"brand_id": TWO}).status_code in (403, 404)
    assert put(f"{ONE}:editor", TWO, "economy", 0).status_code in (403, 404)


def test_one_brand_never_takes_every_place_of_the_client(c, db):
    """Two places, brand one runs one and asks for the second while brand two waits: brand two goes first."""
    st, ran = store(c), []
    fence = {b: A.ok(c.get(f"{AU}/takeovers/{b}", headers=W.h(f"{b}:editor")))["fence"] for b in (ONE, TWO)}

    def queue(brand: str, status: str) -> str:
        rid = str(uuid.uuid4())
        with db.scoped(T) as conn:
            conn.execute(text(
                "INSERT INTO automation_runs (run_id, tenant_id, brand_id, automation_id, automation_version, trigger,"
                " idempotency_key, status, estimated_cost_microcredits, attempt, detail, created_by) VALUES (:r, :t, :b, :a, 1,"
                " 'manual', :k, :s, 1, 1, CAST(:d AS jsonb), 'x')"),
                {"r": rid, "t": T, "b": brand, "a": c.auto[brand], "k": rid, "s": status,
                 "d": json.dumps({"plan": {}, "takeover_fence": fence[brand]})})
        return rid

    def go(rid: str, brand: str) -> str:
        return st.execute(W.p(f"{brand}:editor"), T, rid, lambda p, plan, run: ran.append(run["brand_id"]) or {
            "run_status": "COMPLETED"})["status"]

    with db.scoped(T) as conn:
        conn.execute(text("UPDATE client_entitlements SET max_concurrent_runs=2 WHERE tenant_id=:t"), {"t": T})
    going, mine, theirs = queue(ONE, "running"), queue(ONE, "queued"), queue(TWO, "queued")
    assert go(mine, ONE) == "queued" and ran == []
    assert go(theirs, TWO) == "succeeded" and ran == [TWO]
    assert go(mine, ONE) == "succeeded" and ran == [TWO, ONE]  # nobody waits any more: the place is free
    with db.scoped(T) as conn:
        conn.execute(text("UPDATE automation_runs SET status='cancelled' WHERE run_id=:r"), {"r": going})
