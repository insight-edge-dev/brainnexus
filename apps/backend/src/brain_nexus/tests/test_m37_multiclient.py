"""Mission 37: multi-client SaaS management, social accounts, Automation Studio and scheduling (DB-backed).

Everything is created through the API (no SQL seeding of clients): three synthetic client organizations, multiple
brands and accounts, independent automations and schedules, scheduler ticks that execute through the existing
production-run pipeline in mock mode. Verifies isolation (clients, brands, accounts, runs, spend), lifecycle
(suspend/reactivate/archive), approval separation, budget + concurrency enforcement, duplicate prevention, DB pins
(paid/publishing/live/production flags) and that no real provider request or publication happened.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientStore
from brain_nexus.core.contracts import Scope
from brain_nexus.scenarios import inprocess

OP = "platform-operator"
CLIENTS = ["m37-alpha", "m37-beta", "m37-gamma"]
TOK = {k: secrets.token_urlsafe(32) for k in ("padmin", "pbot", "outsider")}
TABLE: dict[str, dict] = {
    TOK["padmin"]: {"actor_id": "m37-platform-admin", "roles": ["platform_admin"], "tenant_id": OP, "human": True},
    TOK["pbot"]: {"actor_id": "m37-platform-bot", "roles": ["platform_admin"], "tenant_id": OP},
    TOK["outsider"]: {"actor_id": "m37-outsider", "roles": ["platform_admin"], "tenant_id": "m37-alpha",
                      "human": True},
}
for c in CLIENTS:
    for role, spec in {
        "admin": {"roles": ["tenant_admin"], "human": True},
        "author": {"roles": ["brand_editor", "publisher"], "human": True},
        "approver": {"roles": ["sandbox_approver"], "human": True},
        "runner": {"roles": ["automation_runner", "publisher", "brand_editor"]},
        "viewer": {"roles": ["client_viewer"], "human": True},
    }.items():
        t = secrets.token_urlsafe(32)
        TOK[f"{c}:{role}"] = t
        TABLE[t] = {"actor_id": f"{c}-{role}", "tenant_id": c, **spec}
    for b in ("one", "two"):  # brand-scoped execution identities (least privilege)
        for role, roles, human in (("runner", ["automation_runner", "publisher", "brand_editor"], False),
                                   ("bauthor", ["brand_editor", "publisher"], True)):
            t = secrets.token_urlsafe(32)
            TOK[f"{c}-{b}:{role}"] = t
            TABLE[t] = {"actor_id": f"{c}-{b}-{role}", "roles": roles, "tenant_id": c, "brand_id": f"{c}-{b}",
                        "human": human}
TOK["alpha:brand2-author"] = secrets.token_urlsafe(32)
TABLE[TOK["alpha:brand2-author"]] = {"actor_id": "m37-alpha-b2-author", "roles": ["brand_editor", "publisher"],
                                     "tenant_id": "m37-alpha", "brand_id": "m37-alpha-two", "human": True}


def H(key: str, idem: bool = False) -> dict[str, str]:
    h = {"Authorization": f"Bearer {TOK[key]}"}
    if idem:
        h["Idempotency-Key"] = f"m37-{uuid.uuid4()}"
    return h


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m37-runs")))
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("m37-media")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m37-cfg") / "absent.json"))
    from brain_nexus.tests.conftest import TOKEN_TABLE

    with inprocess.build_client(settings, db, {**TOKEN_TABLE, **TABLE}) as client:
        yield client
    mp.undo()


@pytest.fixture(scope="module")
def onboarded(c):
    plan = c.put("/sandbox/v1/platform/plans", headers=H("padmin"), json={
        "plan_id": "m37-growth", "name": "Growth (synthetic)", "limits": {"max_brands": 3, "max_accounts": 12,
                                                                         "max_automations": 6,
                                                                         "max_concurrent_runs": 2},
        "entitlements": {"automation_studio": True}})
    assert plan.status_code == 200, plan.text
    assert plan.json()["price_status"] == "PENDING_OWNER"
    out = {}
    for i, cid in enumerate(CLIENTS):
        r = c.post("/sandbox/v1/platform/clients", headers=H("padmin"), json={
            "tenant_id": cid, "display_name": f"Client {cid} (synthetic)", "plan_id": "m37-growth",
            "settings": {"default_timezone": "Asia/Kolkata", "approval_policy": "single_independent"},
            "brands": [{"brand_id": f"{cid}-one", "name": "Brand one"},
                       {"brand_id": f"{cid}-two", "name": "Brand two", "regulated": i == 0}],
            "spend_limit_microcredits": 200_000})
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["status"] == "onboarding" and body["paid_execution_enabled"] is False
        assert body["entitlements"]["max_accounts"] == 12
        act = c.post(f"/sandbox/v1/platform/clients/{cid}/status", headers=H("padmin"),
                     json={"status": "active", "reason": "onboarding complete", "expected_version": body["version"]})
        assert act.status_code == 200, act.text
        out[cid] = act.json()
    return out


# ---- platform administration ----------------------------------------------------------------------------------
def test_platform_admin_is_narrow(c, onboarded):
    body = {"tenant_id": "m37-nope", "display_name": "x"}
    assert c.post("/sandbox/v1/platform/clients", headers=H("pbot"), json=body).json()["error_code"] == "FORBIDDEN"
    r = c.post("/sandbox/v1/platform/clients", headers=H("outsider"), json=body)
    assert r.status_code == 403 and r.json()["error_code"] == "PLATFORM_SCOPE_REQUIRED"
    r = c.post("/sandbox/v1/platform/clients", headers=H("m37-alpha:admin"), json=body)
    assert r.json()["error_code"] == "PLATFORM_ADMIN_REQUIRED"
    assert c.get("/sandbox/v1/platform/overview", headers=H("m37-beta:admin")).status_code == 403
    assert c.get("/sandbox/v1/platform/clients", headers=H("m37-alpha:viewer")).status_code == 403


def test_platform_overview_and_list_use_real_counts(c, onboarded, admin_engine):
    lst = c.get("/sandbox/v1/platform/clients?q=m37-", headers=H("padmin")).json()
    ids = [x["tenant_id"] for x in lst["items"]]
    assert set(CLIENTS) <= set(ids) and OP not in ids and lst["total"] >= 3
    alpha = next(x for x in lst["items"] if x["tenant_id"] == "m37-alpha")
    assert alpha["counts"]["brands"] == 2 and alpha["status"] == "active"
    ov = c.get("/sandbox/v1/platform/overview", headers=H("padmin")).json()
    assert ov["clients"]["active"] >= 3 and ov["governance"]["paid_execution"] is False
    # Ground truth, not an assumed 0: other tests in this throwaway DB record non-mock requests (fake transports).
    with admin_engine.connect() as conn:
        real = conn.execute(text(
            "SELECT count(*) FROM provider_requests r JOIN tenants t USING (tenant_id)"
            " WHERE t.tenant_id <> :op AND NOT (r.provider_id = 'mock' OR r.synthetic)"), {"op": OP}).scalar_one()
    assert ov["provider_requests"]["real"] == real
    page = c.get("/sandbox/v1/platform/clients?q=m37-&limit=1&offset=1", headers=H("padmin")).json()
    assert len(page["items"]) == 1 and page["total"] == lst["total"]


def test_duplicate_client_and_bad_ids_refused(c, onboarded):
    r = c.post("/sandbox/v1/platform/clients", headers=H("padmin"), json={"tenant_id": "m37-alpha",
                                                                          "display_name": "again"})
    assert r.status_code == 409 and r.json()["error_code"] == "CLIENT_EXISTS"
    assert c.post("/sandbox/v1/platform/clients", headers=H("padmin"),
                  json={"tenant_id": "Bad_ID", "display_name": "x"}).status_code == 422
    r = c.post("/sandbox/v1/platform/clients", headers=H("padmin"),
               json={"tenant_id": "m37-badset", "display_name": "x", "settings": {"shell": "rm -rf"}})
    assert r.status_code == 422


def test_client_workspace_isolation_and_client_admin(c, onboarded):
    got = c.get("/sandbox/v1/clients/m37-alpha", headers=H("m37-alpha:viewer"))
    assert got.status_code == 200 and {b["brand_id"] for b in got.json()["brands"]} == {"m37-alpha-one",
                                                                                         "m37-alpha-two"}
    assert c.get("/sandbox/v1/clients/m37-beta", headers=H("m37-alpha:admin")).status_code == 403
    assert c.get("/sandbox/v1/clients/m37-beta", headers=H("m37-alpha:viewer")).status_code == 403
    v = got.json()["version"]
    r = c.patch("/sandbox/v1/clients/m37-alpha", headers=H("m37-alpha:author"),
                json={"expected_version": v, "display_name": "x"})
    assert r.json()["error_code"] == "CLIENT_ADMIN_REQUIRED"
    r = c.patch("/sandbox/v1/clients/m37-alpha", headers=H("m37-alpha:admin"),
                json={"expected_version": v, "plan_id": None})
    assert r.json()["error_code"] == "PLATFORM_ADMIN_REQUIRED"
    r = c.patch("/sandbox/v1/clients/m37-alpha", headers=H("m37-alpha:admin"),
                json={"expected_version": v, "settings": {"brand_voice": "calm, precise"}})
    assert r.status_code == 200 and r.json()["settings"]["brand_voice"] == "calm, precise"
    stale = c.patch("/sandbox/v1/clients/m37-alpha", headers=H("m37-alpha:admin"),
                    json={"expected_version": v, "display_name": "stale"})
    assert stale.json()["error_code"] == "VERSION_CONFLICT"
    assert c.patch("/sandbox/v1/clients/m37-alpha", headers=H("m37-alpha:viewer"),
                   json={"expected_version": 0}).status_code == 403


def test_brands_respect_limits(c, onboarded):
    r = c.post("/sandbox/v1/clients/m37-gamma/brands", headers=H("m37-gamma:admin"),
               json={"brand_id": "m37-gamma-three", "name": "Brand three"})
    assert r.status_code == 201 and r.json()["properties"][0]["property_id"] == "m37-gamma-three-main"
    r = c.post("/sandbox/v1/clients/m37-gamma/brands", headers=H("m37-gamma:admin"),
               json={"brand_id": "m37-gamma-four", "name": "Brand four"})
    assert r.status_code == 422 and r.json()["error_code"] == "LIMIT_EXCEEDED"
    assert c.post("/sandbox/v1/clients/m37-beta/brands", headers=H("m37-gamma:admin"),
                  json={"brand_id": "m37-x", "name": "x"}).status_code == 403


# ---- social accounts ------------------------------------------------------------------------------------------
def _acct(c, client, brand, platform, handle, key=None, **kw):
    return c.post(f"/sandbox/v1/accounts", headers=H(key or f"{client}:admin"),
                  json={"brand_id": brand, "platform": platform, "handle": handle, "display_name": handle,
                        "timezone": "Asia/Kolkata", "approved_formats": ["whatsapp_text"], **kw})


@pytest.fixture(scope="module")
def accounts(c, onboarded):
    out = {}
    for cid in CLIENTS:
        for b in (f"{cid}-one", f"{cid}-two"):
            for n in range(2):
                r = _acct(c, cid, b, "whatsapp", f"{b}-wa-{n}", budget_microcredits=100_000,
                          credential_ref=f"vault://bn/{cid}/{b}/wa-{n}")
                assert r.status_code == 201, r.text
                out[f"{b}:wa{n}"] = r.json()
            r = _acct(c, cid, b, "youtube", f"{b}-yt", approved_formats=["youtube_short"])
            assert r.status_code == 201, r.text
            out[f"{b}:yt"] = r.json()
    return out


def test_accounts_lifecycle_and_platform_gate(c, accounts):
    a = accounts["m37-alpha-one:wa0"]
    assert a["status"] == "draft" and a["live_enabled"] is False and a["credential_configured"] is True
    assert "token" not in str(a).lower() or "vault://" in a["credential_ref"]
    r = c.post(f"/sandbox/v1/accounts/{a['account_id']}/status", headers=H("m37-alpha:admin"),
               json={"status": "pending_authorization", "expected_version": a["version"], "reason": "setup"})
    assert r.status_code == 200 and r.json()["authorization_state"] == "pending"
    r = c.post(f"/sandbox/v1/accounts/{a['account_id']}/status", headers=H("m37-alpha:admin"),
               json={"status": "connected_synthetic", "expected_version": r.json()["version"],
                     "reason": "manual admin verification (synthetic)"})
    assert r.status_code == 200 and r.json()["status"] == "connected_synthetic"
    yt = accounts["m37-alpha-one:yt"]
    r = c.post(f"/sandbox/v1/accounts/{yt['account_id']}/status", headers=H("m37-alpha:admin"),
               json={"status": "pending_authorization", "expected_version": 0, "reason": "setup"})
    assert r.json()["error_code"] == "CREDENTIAL_REF_REQUIRED"
    ig = _acct(c, "m37-alpha", "m37-alpha-one", "instagram", "alpha-ig")
    assert ig.status_code == 201 and ig.json()["status"] == "disabled"
    assert ig.json()["disabled_reason"] == "PLATFORM_DISABLED"
    r = c.post(f"/sandbox/v1/accounts/{ig.json()['account_id']}/status", headers=H("m37-alpha:admin"),
               json={"status": "draft", "expected_version": 0, "reason": "try enabling"})
    assert r.status_code == 403 and r.json()["error_code"] == "PLATFORM_DISABLED"
    web = _acct(c, "m37-alpha", "m37-alpha-one", "website", "alpha-web")
    assert web.json()["disabled_reason"] == "WEBSITE_SCOPE_PENDING"


def test_accounts_refuse_secrets_and_cross_scope(c, accounts):
    r = _acct(c, "m37-beta", "m37-beta-one", "whatsapp", "beta-secret",
              instructions="use key sk-" + "A" * 24)
    assert r.status_code == 422 and r.json()["error_code"] == "SECRET_REFUSED"
    r = _acct(c, "m37-beta", "m37-beta-one", "whatsapp", "beta-raw", credential_ref="ya29.rawtoken")
    assert r.status_code == 422
    assert _acct(c, "m37-beta", "m37-alpha-one", "whatsapp", "cross").status_code == 404
    assert _acct(c, "m37-beta", "m37-beta-one", "whatsapp", "viewer", key="m37-beta:viewer").status_code == 403
    assert _acct(c, "m37-beta", "m37-beta-one", "whatsapp", "bot", key="m37-beta:runner").status_code == 403
    mine = c.get("/sandbox/v1/accounts", headers=H("m37-beta:viewer")).json()
    assert mine["total"] == 6 and all(x["tenant_id"] == "m37-beta" for x in mine["items"])
    alpha_id = accounts["m37-alpha-one:wa1"]["account_id"]
    assert c.get(f"/sandbox/v1/accounts/{alpha_id}", headers=H("m37-beta:admin")).status_code == 404
    b2 = c.get("/sandbox/v1/accounts", headers=H("alpha:brand2-author")).json()
    assert {x["brand_id"] for x in b2["items"]} == {"m37-alpha-two"}
    assert c.patch(f"/sandbox/v1/accounts/{alpha_id}", headers=H("alpha:brand2-author"),
                   json={"expected_version": 0, "display_name": "x"}).status_code == 403


def test_account_update_is_versioned(c, accounts):
    a = accounts["m37-gamma-one:wa1"]
    r = c.patch(f"/sandbox/v1/accounts/{a['account_id']}", headers=H("m37-gamma:admin"),
                json={"expected_version": a["version"], "target_audience": "new traders, Hindi + English",
                      "posting_frequency": {"per_day": 3}, "content_categories": ["risk", "basics"]})
    assert r.status_code == 200 and r.json()["version"] == a["version"] + 1
    r = c.patch(f"/sandbox/v1/accounts/{a['account_id']}", headers=H("m37-gamma:admin"),
                json={"expected_version": a["version"], "display_name": "stale"})
    assert r.json()["error_code"] == "VERSION_CONFLICT"
    r = c.patch(f"/sandbox/v1/accounts/{a['account_id']}", headers=H("m37-gamma:admin"),
                json={"expected_version": a["version"] + 1, "posting_frequency": {"per_day": 500}})
    assert r.status_code == 422


# ---- automation studio ----------------------------------------------------------------------------------------
def _approved(c, cid, brand, template="whatsapp_educational", name="Daily education", acct=None):
    r = c.post("/sandbox/v1/automations", headers=H(f"{cid}:author"),
               json={"brand_id": brand, "name": name, "template_id": template,
                     "settings": {"account_ids": [acct] if acct else []}})
    assert r.status_code == 201, r.text
    aid = r.json()["automation_id"]
    v = c.post(f"/sandbox/v1/automations/{aid}/versions/1/validate", headers=H(f"{cid}:author"))
    assert v.status_code == 200 and v.json()["valid"], v.text
    self_ok = c.post(f"/sandbox/v1/automations/{aid}/versions/1/approve", headers=H(f"{cid}:author"),
                     json={"note": "self"})
    assert self_ok.status_code == 403
    ap = c.post(f"/sandbox/v1/automations/{aid}/versions/1/approve", headers=H(f"{cid}:approver"),
                json={"note": "independent synthetic review"})
    assert ap.status_code == 200, ap.text
    st = c.post(f"/sandbox/v1/automations/{aid}/status", headers=H(f"{cid}:author"),
                json={"status": "active", "expected_version": ap.json()["version"]})
    assert st.status_code == 200, st.text
    return st.json()


def test_catalog_and_templates(c, onboarded):
    cat = c.get("/sandbox/v1/automations/catalog", headers=H("m37-alpha:author")).json()
    types = {n["type"] for n in cat["nodes"]}
    assert {"schedule_trigger", "presenter_generation", "financial_claim_validation", "human_approval",
            "authorized_publication"} <= types
    assert cat["mandatory_controls"] == ["financial_claim_validation", "quality_assurance", "human_approval"]
    tpl = c.get("/sandbox/v1/automations/templates", headers=H("m37-alpha:author")).json()["items"]
    assert {t["template_id"] for t in tpl} >= {"whatsapp_educational", "youtube_short", "youtube_longform_presenter"}


def test_editor_rejects_unsafe_definitions(c, onboarded):
    tpl = c.get("/sandbox/v1/automations/templates", headers=H("m37-beta:author")).json()["items"][0]["definition"]

    def check(defn):
        r = c.post("/sandbox/v1/automations/validate", headers=H("m37-beta:author"),
                   json={"brand_id": "m37-beta-one", "definition": defn})
        assert r.status_code == 200, r.text
        return {i["code"] for i in r.json()["issues"]}

    import copy

    no_approval = copy.deepcopy(tpl)
    appr = next(n["id"] for n in no_approval["nodes"] if n["type"] == "human_approval")
    qa = next(n["id"] for n in no_approval["nodes"] if n["type"] == "quality_assurance")
    nxt = next(n["id"] for n in no_approval["nodes"] if n["type"] == "scheduling_preparation")
    no_approval["nodes"] = [n for n in no_approval["nodes"] if n["id"] != appr]
    no_approval["edges"] = [e for e in no_approval["edges"] if appr not in (e["from"], e["to"])] + [
        {"from": qa, "to": nxt}]
    assert {"MANDATORY_CONTROL_MISSING", "INCOMPATIBLE_CONNECTION"} <= check(no_approval)
    cyc = copy.deepcopy(tpl)
    cyc["edges"].append({"from": cyc["nodes"][-1]["id"], "to": cyc["nodes"][1]["id"]})
    assert "CYCLE" in check(cyc) or "INCOMPATIBLE_CONNECTION" in check(cyc)
    code = copy.deepcopy(tpl)
    code["nodes"].append({"id": "evil", "type": "python_code", "config": {"source": "import os"}})
    assert "UNKNOWN_NODE_TYPE" in check(code)
    extra = copy.deepcopy(tpl)
    extra["nodes"][1]["config"] = {"url": "http://example.invalid"}
    assert "NODE_CONFIG_INVALID" in check(extra)
    pricey = copy.deepcopy(tpl)
    pricey["settings"]["budget_microcredits"] = 10_000_000
    assert "BUDGET_ABOVE_LIMIT" in check(pricey)
    ghost = copy.deepcopy(tpl)
    ghost["settings"]["account_ids"] = ["m37-alpha-one-whatsapp-deadbeef"]
    assert "ACCOUNT_NOT_ELIGIBLE" in check(ghost)


def test_versions_clone_and_archive(c, accounts):
    a = _approved(c, "m37-beta", "m37-beta-two", name="Versioned")
    aid = a["automation_id"]
    defn = a["latest_definition"]
    defn["settings"]["topic_hint"] = "Position sizing for beginners"
    r = c.post(f"/sandbox/v1/automations/{aid}/versions", headers=H("m37-beta:author"),
               json={"expected_latest_version": 1, "definition": defn})
    assert r.status_code == 201 and r.json()["latest_version"] == 2 and r.json()["approved_version"] == 1
    stale = c.post(f"/sandbox/v1/automations/{aid}/versions", headers=H("m37-beta:author"),
                   json={"expected_latest_version": 1, "definition": defn})
    assert stale.json()["error_code"] == "VERSION_CONFLICT"
    early = c.post(f"/sandbox/v1/automations/{aid}/versions/2/approve", headers=H("m37-beta:approver"),
                   json={"note": "not validated yet"})
    assert early.json()["error_code"] == "NOT_VALIDATED"
    c.post(f"/sandbox/v1/automations/{aid}/versions/2/validate", headers=H("m37-beta:author"))
    ok = c.post(f"/sandbox/v1/automations/{aid}/versions/2/approve", headers=H("m37-beta:approver"),
                json={"note": "approve v2"})
    states = {v["version"]: v["state"] for v in ok.json()["versions"]}
    assert states == {1: "SUPERSEDED", 2: "APPROVED"}
    cross = c.post(f"/sandbox/v1/automations/{aid}/versions/2/approve", headers=H("m37-alpha:approver"),
                   json={"note": "cross-client"})
    assert cross.status_code == 404
    cl = c.post(f"/sandbox/v1/automations/{aid}/clone", headers=H("m37-beta:author"), json={"name": "Copy"})
    assert cl.status_code == 201 and cl.json()["status"] == "draft" and cl.json()["cloned_from"] == aid
    arch = c.post(f"/sandbox/v1/automations/{cl.json()['automation_id']}/status", headers=H("m37-beta:author"),
                  json={"status": "archived", "expected_version": cl.json()["version"]})
    assert arch.json()["status"] == "archived"


def test_db_pins_hold(db, admin_engine, onboarded, accounts):
    stmts = ["UPDATE tenants SET paid_execution_enabled=true WHERE tenant_id='m37-alpha'",
             "UPDATE tenants SET publishing_enabled=true WHERE tenant_id='m37-alpha'",
             "UPDATE social_accounts SET live_enabled=true WHERE tenant_id='m37-alpha'",
             "UPDATE subscription_plans SET price_status='SET' WHERE plan_id='m37-growth'",
             "DELETE FROM tenant_lifecycle_events WHERE tenant_id='m37-alpha'"]
    for s in stmts:
        with pytest.raises(DBAPIError):
            with admin_engine.begin() as conn:
                conn.execute(text(s))
    with db.scoped("m37-beta") as conn:  # forced RLS: another client's rows are invisible
        assert conn.execute(text("SELECT count(*) FROM social_accounts WHERE tenant_id='m37-alpha'")).scalar() == 0
        assert conn.execute(text("SELECT count(*) FROM tenants")).scalar() == 1
        with pytest.raises(DBAPIError):
            conn.execute(text("INSERT INTO subscription_plans (plan_id, name, created_by) VALUES"
                              " ('m37-rogue', 'x', 'x')"))


# ---- scheduling + execution + end-to-end ------------------------------------------------------------------------
def _schedule(c, cid, aid, acct, times=("09:00",), tz="Asia/Kolkata"):
    r = c.post(f"/sandbox/v1/automations/{aid}/schedules", headers=H(f"{cid}:author"),
               json={"kind": "daily", "spec": {"times": list(times)}, "timezone": tz, "account_id": acct})
    assert r.status_code == 201, r.text
    return r.json()


def _tick(c, cid, now, execute=True, brand="one"):
    r = c.post("/sandbox/v1/automations/scheduler/tick", headers=H(f"{cid}-{brand}:runner"),
               json={"now": now.isoformat(), "execute": execute})
    assert r.status_code == 200, r.text
    return r.json()


def test_end_to_end_three_clients(c, db, admin_engine, accounts):
    before = {}
    with admin_engine.begin() as conn:
        before["real"] = conn.execute(text("SELECT count(*) FROM provider_requests WHERE NOT synthetic"
                                           " OR provider_id <> 'mock'")).scalar_one()
        before["pub"] = conn.execute(text("SELECT count(*) FROM publish_records")).scalar_one()
    autos, scheds = {}, {}
    for cid in CLIENTS:
        acct = accounts[f"{cid}-one:wa1"]["account_id"]
        a = _approved(c, cid, f"{cid}-one", name=f"{cid} daily", acct=acct)
        autos[cid] = a
        scheds[cid] = _schedule(c, cid, a["automation_id"], acct)
    # A slot strictly after each schedule's first next_run_at, so it is due now.
    due_at = {cid: datetime.fromisoformat(s["next_run_at"].replace("Z", "+00:00")) + timedelta(minutes=1)
              for cid, s in scheds.items()}
    results = {cid: _tick(c, cid, due_at[cid]) for cid in CLIENTS}
    for cid, res in results.items():
        assert res["refused"] is None and len(res["queued"]) == 1, res
        runs = c.get("/sandbox/v1/automations/runs", headers=H(f"{cid}:viewer")).json()["items"]
        assert res["executed"] and res["executed"][0]["status"] in ("awaiting_approval", "held", "succeeded"), (
            [(st["key"], st["status"], st.get("reason")) for st in c.get(
                f"/sandbox/v1/production/runs/{runs[0]['detail']['result'].get('run_id')}",
                headers=H(f"{cid}-one:runner")).json().get("stages", []) if st["status"] not in ("PASS", "PENDING")])
    # duplicate prevention: the same slot never runs twice
    again = _tick(c, "m37-alpha", due_at["m37-alpha"])
    assert again["queued"] == []
    # each client sees only its own runs and plans
    for cid in CLIENTS:
        runs = c.get("/sandbox/v1/automations/runs", headers=H(f"{cid}:viewer")).json()
        assert runs["total"] >= 1 and all(r["tenant_id"] == cid for r in runs["items"])
        assert all(r["synthetic"] is True for r in runs["items"])
        prod = runs["items"][0]["detail"]["result"]
        assert prod.get("published") is False
    with db.scoped("m37-alpha") as conn:
        assert conn.execute(text("SELECT count(*) FROM automation_runs WHERE tenant_id <> 'm37-alpha'")).scalar() == 0
        assert conn.execute(text("SELECT count(*) FROM brain_executions")).scalar() >= 1
    # suspending one client stops its scheduler and runs; the others continue
    cur = c.get("/sandbox/v1/clients/m37-beta", headers=H("padmin")).json()
    s = c.post("/sandbox/v1/platform/clients/m37-beta/status", headers=H("padmin"),
               json={"status": "suspended", "reason": "synthetic suspension drill", "expected_version": cur["version"]})
    assert s.status_code == 200 and s.json()["status"] == "suspended"
    later = due_at["m37-beta"] + timedelta(days=1)
    assert _tick(c, "m37-beta", later)["refused"] == "CLIENT_SUSPENDED"
    r = c.post(f"/sandbox/v1/automations/{autos['m37-beta']['automation_id']}/runs", headers=H("m37-beta-one:bauthor",
               idem=True), json={"trigger": "manual"})
    assert r.status_code == 403 and r.json()["error_code"] == "CLIENT_SUSPENDED"
    assert _acct(c, "m37-beta", "m37-beta-one", "whatsapp", "while-suspended").status_code == 403
    pr = c.post("/sandbox/v1/production/runs", headers=H("m37-beta-one:bauthor", idem=True),
                json={"brand_id": "m37-beta-one", "pipeline": "whatsapp", "ai_mode": "mock"})
    assert pr.status_code == 403 and pr.json()["error_code"] == "CLIENT_SUSPENDED", pr.text
    cr = c.post("/sandbox/v1/content-requests", headers=H("m37-beta-one:bauthor", idem=True),
                json={"brand_id": "m37-beta-one", "property_id": "m37-beta-one-main", "platform": "whatsapp",
                      "channel_id": "m37-beta-one-whatsapp-1", "brief": "refused while suspended",
                      "format": "text"})
    assert cr.status_code == 403 and cr.json()["error_code"] == "CLIENT_SUSPENDED", cr.text
    import hashlib
    txt = "refused while suspended"
    sha = hashlib.sha256(txt.encode("utf-8")).hexdigest()
    po = c.post("/sandbox/v1/creative/video/presenter/orchestrate", headers=H("m37-beta-one:bauthor"),
                json={"brand_id": "m37-beta-one", "workflow_id": "W09", "script_sha256": sha,
                      "chunks": [{"index": 0, "sha256": sha, "chars": len(txt), "text": txt}]})
    assert po.status_code == 403 and po.json()["error_code"] == "CLIENT_SUSPENDED", po.text
    hist = c.get("/sandbox/v1/automations/runs", headers=H("m37-beta:viewer")).json()
    assert hist["total"] >= 1  # history preserved
    g = _tick(c, "m37-gamma", due_at["m37-gamma"] + timedelta(days=1))
    assert g["refused"] is None and len(g["queued"]) == 1
    # reactivate
    cur = c.get("/sandbox/v1/clients/m37-beta", headers=H("padmin")).json()
    assert c.post("/sandbox/v1/platform/clients/m37-beta/status", headers=H("padmin"),
                  json={"status": "active", "reason": "drill over", "expected_version": cur["version"]}
                  ).status_code == 200
    life = c.get("/sandbox/v1/clients/m37-beta/lifecycle", headers=H("m37-beta:admin")).json()["items"]
    assert [e["to_status"] for e in life][:3] == ["active", "suspended", "active"]
    with pytest.raises(DBAPIError):
        with admin_engine.begin() as conn:
            conn.execute(text("UPDATE automations SET production_enabled=true WHERE tenant_id='m37-alpha'"))
    # nothing real happened
    with admin_engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM provider_requests WHERE NOT synthetic"
                                 " OR provider_id <> 'mock'")).scalar_one() == before["real"]
        assert conn.execute(text("SELECT count(*) FROM publish_records")).scalar_one() == before["pub"]


def test_manual_runs_budget_concurrency_cancel_retry(c, admin_engine, accounts):
    cid = "m37-gamma"
    acct = accounts[f"{cid}-two:wa0"]["account_id"]
    a = _approved(c, cid, f"{cid}-two", name="Budgeted", acct=acct)
    aid = a["automation_id"]
    key = f"m37-{uuid.uuid4()}"
    tenant_wide = c.post(f"/sandbox/v1/automations/{aid}/runs", headers=H(f"{cid}:author", idem=True),
                         json={"trigger": "test"})
    assert tenant_wide.json()["error_code"] == "BRAND_SCOPED_PRINCIPAL_REQUIRED"
    hdr = {**H(f"{cid}-two:bauthor"), "Idempotency-Key": key}
    first = c.post(f"/sandbox/v1/automations/{aid}/runs", headers=hdr, json={"trigger": "test", "account_id": acct})
    assert first.status_code == 202, first.text
    replay = c.post(f"/sandbox/v1/automations/{aid}/runs", headers=hdr, json={"trigger": "test", "account_id": acct})
    assert replay.status_code == 200 and replay.json()["run_id"] == first.json()["run_id"]
    assert c.post(f"/sandbox/v1/automations/{aid}/runs", headers=H(f"{cid}:viewer", idem=True),
                  json={"trigger": "manual"}).status_code == 403
    assert c.post(f"/sandbox/v1/automations/{aid}/runs", headers=H("m37-alpha:author", idem=True),
                  json={"trigger": "manual"}).status_code == 404
    # account budget: 100_000 per month; each run's ceiling is 4_000 -> push usage near the budget
    with admin_engine.begin() as conn:
        conn.execute(text("UPDATE social_accounts SET budget_microcredits=6000 WHERE account_id=:a"), {"a": acct})
    over = c.post(f"/sandbox/v1/automations/{aid}/runs", headers=H(f"{cid}-two:bauthor", idem=True),
                  json={"trigger": "manual", "account_id": acct})
    assert over.status_code == 402 and over.json()["error_code"] == "ACCOUNT_BUDGET_EXCEEDED"
    # concurrency: two runs marked running fill the cap of 2
    with admin_engine.begin() as conn:
        conn.execute(text("UPDATE social_accounts SET budget_microcredits=NULL WHERE account_id=:a"), {"a": acct})
        conn.execute(text("UPDATE automation_runs SET status='running' WHERE tenant_id=:t AND status IN"
                          " ('awaiting_approval','held','succeeded')"), {"t": cid})
        n = conn.execute(text("SELECT count(*) FROM automation_runs WHERE tenant_id=:t AND status='running'"),
                         {"t": cid}).scalar_one()
    if n >= 2:
        busy = c.post(f"/sandbox/v1/automations/{aid}/runs", headers=H(f"{cid}-two:bauthor", idem=True),
                      json={"trigger": "manual"})
        assert busy.status_code == 429 and busy.json()["error_code"] == "CONCURRENCY_LIMIT"
    rid = first.json()["run_id"]
    can = c.post(f"/sandbox/v1/automations/runs/{rid}/cancel", headers=H(f"{cid}:author"),
                 json={"reason": "operator cancelled"})
    assert can.status_code == 200 and can.json()["status"] == "cancelled"
    assert c.post(f"/sandbox/v1/automations/runs/{rid}/cancel", headers=H(f"{cid}:author"),
                  json={"reason": "again"}).json()["error_code"] == "RUN_FINISHED"
    with admin_engine.begin() as conn:
        conn.execute(text("UPDATE automation_runs SET status='failed' WHERE tenant_id=:t AND status='running'"),
                     {"t": cid})
        failed = conn.execute(text("SELECT run_id FROM automation_runs WHERE tenant_id=:t AND status='failed'"
                                   " AND automation_id=:a LIMIT 1"), {"t": cid, "a": uuid.UUID(aid)}).scalar()
    if failed:
        rt = c.post(f"/sandbox/v1/automations/runs/{failed}/retry", headers=H(f"{cid}-two:bauthor"))
        assert rt.status_code == 200, rt.text
        assert rt.json()["attempt"] == 2


def test_archive_needs_suspension_and_is_terminal(c, onboarded):
    r = c.post("/sandbox/v1/platform/clients", headers=H("padmin"), json={"tenant_id": "m37-temp",
                                                                          "display_name": "Temporary"})
    assert r.status_code == 201, r.text
    v = r.json()["version"]
    r = c.post("/sandbox/v1/platform/clients/m37-temp/status", headers=H("padmin"),
               json={"status": "active", "reason": "go live", "expected_version": v})
    assert r.status_code == 200, r.text
    bad = c.post("/sandbox/v1/platform/clients/m37-temp/status", headers=H("padmin"),
                 json={"status": "archived", "reason": "skip suspension", "expected_version": r.json()["version"]})
    assert bad.json()["error_code"] == "INVALID_TRANSITION"
    s = c.post("/sandbox/v1/platform/clients/m37-temp/status", headers=H("padmin"),
               json={"status": "suspended", "reason": "wind down", "expected_version": r.json()["version"]})
    a = c.post("/sandbox/v1/platform/clients/m37-temp/status", headers=H("padmin"),
               json={"status": "archived", "reason": "closed", "expected_version": s.json()["version"]})
    assert a.status_code == 200 and a.json()["status"] == "archived"
    back = c.post("/sandbox/v1/platform/clients/m37-temp/status", headers=H("padmin"),
                  json={"status": "active", "reason": "undo", "expected_version": a.json()["version"]})
    assert back.status_code == 409


def test_platform_actions_are_audited_in_both_chains(db, onboarded):
    from brain_nexus.core.audit import load_chain, verify_chain
    from brain_nexus.config.settings import load_settings

    key = load_settings().audit_hmac_key
    for t in ("m37-alpha", OP):
        with db.scoped(t) as conn:
            rows = load_chain(conn, t)
        types = [r["event"]["envelope"]["event_type"] for r in rows]
        assert "client.created" in types and "client.active" in types
        assert verify_chain(rows, key)[0]


def test_usage_summaries_are_isolated_and_supplier_costs_restricted(c, accounts, db, settings):
    """Runs after the end-to-end test (module order): alpha has at least one scheduled run this month."""
    admin = c.get("/sandbox/v1/clients/m37-alpha/usage", headers=H("m37-alpha:admin")).json()
    assert admin["supplier_costs_visible"] is True and isinstance(admin["supplier_costs"], list)
    assert admin["reserved_ceiling_microcredits"] >= 1 and admin["prices"] == "PENDING_OWNER"
    assert all(x["actual_cost_microcredits"] is None for x in admin["by_brand"])  # mock: not reported, never 0
    # the same administrator, signed in as a person: what the suppliers cost is not in the answer of the server
    store = ClientStore(db, settings)
    signed_in = store.usage(Principal("m37-alpha-admin", frozenset({"tenant_admin"}), Scope(tenant_id="m37-alpha", brand_id=None, property_id=None), human=True, session_id="s"), "m37-alpha")
    assert signed_in["supplier_costs"] is None and signed_in["supplier_costs_visible"] is False
    assert signed_in["reserved_ceiling_microcredits"] == admin["reserved_ceiling_microcredits"]  # its own limits stay readable
    assert all(x["actual_cost_microcredits"] is None for k in ("by_brand", "by_account", "by_automation") for x in signed_in[k])
    viewer = c.get("/sandbox/v1/clients/m37-alpha/usage", headers=H("m37-alpha:viewer")).json()
    assert viewer["supplier_costs"] is None and viewer["supplier_costs_visible"] is False
    assert c.get("/sandbox/v1/clients/m37-beta/usage", headers=H("m37-alpha:admin")).status_code == 403
    padm = c.get("/sandbox/v1/clients/m37-beta/usage", headers=H("padmin")).json()
    assert padm["tenant_id"] == "m37-beta" and all(x["key"] != "m37-alpha-one" for x in padm["by_brand"])
    b2 = c.get("/sandbox/v1/clients/m37-alpha/usage", headers=H("alpha:brand2-author")).json()
    assert all(x["key"] == "m37-alpha-two" for x in b2["by_brand"])
    assert c.get("/sandbox/v1/clients/m37-alpha/usage?month=2027-13", headers=H("m37-alpha:admin")).status_code == 422
