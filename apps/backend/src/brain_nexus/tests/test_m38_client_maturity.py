"""Mission 38 lane E: multi-client SaaS maturity (DB-backed; sandbox, pre-T00; PROPOSED beyond RC4).

Three synthetic clients are created **only through the API** (no SQL seeding), each with two brands and several
accounts per brand. Covers: team management (allowlist, self-escalation, last admin, suspended/archived rules) and
the roster overlay on OIDC-session principals; in-app notifications (client lifecycle, account status, run
failed/held trigger, budget threshold trigger); audit history from the tenant's own HMAC chain; the media library;
monthly analytics with ``None`` where nothing ran; per-brand policies; account suspension; and cross-client denial on
every new endpoint. No real provider request and no publication happens.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.core.team import TEAM_ROLES, check_roles
from brain_nexus.core.clients import ClientError
from brain_nexus.scenarios import inprocess

OP = "platform-operator"
CL = ["m38-alpha", "m38-beta", "m38-gamma"]
TOK: dict[str, str] = {"padmin": secrets.token_urlsafe(32)}
TABLE: dict[str, dict] = {TOK["padmin"]: {"actor_id": "m38-platform-admin", "roles": ["platform_admin"],
                                          "tenant_id": OP, "human": True}}
for _c in CL:
    for _role, _spec in {
        "admin": {"roles": ["tenant_admin"], "human": True},
        "admin2": {"roles": ["tenant_admin"], "human": True},
        "author": {"roles": ["brand_editor", "publisher"], "human": True},
        "approver": {"roles": ["sandbox_approver"], "human": True},
        "viewer": {"roles": ["client_viewer"], "human": True},
    }.items():
        _t = secrets.token_urlsafe(32)
        TOK[f"{_c}:{_role}"] = _t
        TABLE[_t] = {"actor_id": f"{_c}-{_role}", "tenant_id": _c, **_spec}
    for _b in ("one", "two"):
        for _role, _roles, _human in (("runner", ["automation_runner", "publisher", "brand_editor"], False),
                                      ("bauthor", ["brand_editor", "publisher"], True),
                                      ("bviewer", ["client_viewer"], True)):
            _t = secrets.token_urlsafe(32)
            TOK[f"{_c}-{_b}:{_role}"] = _t
            TABLE[_t] = {"actor_id": f"{_c}-{_b}-{_role}", "roles": _roles, "tenant_id": _c,
                         "brand_id": f"{_c}-{_b}", "human": _human}

# Simulated OIDC sessions (the real session path is replaced by a test hook; everything after it is production code).
SESS = {
    "alpha-sess": Principal(actor_id="m38-alpha-sess", roles=frozenset({"brand_editor", "publisher"}),
                            scope=Scope(tenant_id="m38-alpha", brand_id=None, property_id=None), human=True),
    "beta-sess": Principal(actor_id="m38-beta-sess", roles=frozenset({"brand_editor", "publisher"}),
                           scope=Scope(tenant_id="m38-beta", brand_id="m38-beta-one", property_id=None), human=True),
}


def H(key: str, idem: bool = False) -> dict[str, str]:
    h = {"Authorization": f"Bearer {TOK[key]}"}
    if idem:
        h["Idempotency-Key"] = f"m38-{uuid.uuid4()}"
    return h


def S(name: str) -> dict[str, str]:
    return {"Authorization": f"Session {name}"}


def U(cid: str, path: str = "") -> str:
    return f"/sandbox/v1/clients/{cid}{path}"


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m38-runs")))
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("m38-media")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m38-cfg") / "absent.json"))
    from brain_nexus.sandbox import auth_router
    from brain_nexus.tests.conftest import TOKEN_TABLE

    real = auth_router.session_principal

    def fake_session(svc, authorization):
        if authorization and authorization.startswith("Session "):
            return SESS[authorization[len("Session "):]]
        return real(svc, authorization)

    mp.setattr(auth_router, "session_principal", fake_session)
    with inprocess.build_client(settings, db, {**TOKEN_TABLE, **TABLE}) as client:
        yield client
    mp.undo()


def _acct(c, cid, brand, platform, handle, **kw):
    r = c.post("/sandbox/v1/accounts", headers=H(f"{cid}:admin"),
               json={"brand_id": brand, "platform": platform, "handle": handle, "display_name": handle,
                     "timezone": "Asia/Kolkata", "approved_formats": ["whatsapp_text"], **kw})
    assert r.status_code == 201, r.text
    return r.json()


def _connect(c, cid, a):
    r = c.post(f"/sandbox/v1/accounts/{a['account_id']}/status", headers=H(f"{cid}:admin"),
               json={"status": "pending_authorization", "expected_version": a["version"], "reason": "setup"})
    assert r.status_code == 200, r.text
    r = c.post(f"/sandbox/v1/accounts/{a['account_id']}/status", headers=H(f"{cid}:admin"),
               json={"status": "connected_synthetic", "expected_version": r.json()["version"],
                     "reason": "manual admin verification (synthetic)"})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope="module")
def world(c):
    """Lifecycle, API only: create organization -> brands -> policies -> accounts -> team."""
    out: dict = {"accounts": {}}
    for i, cid in enumerate(CL):
        r = c.post("/sandbox/v1/platform/clients", headers=H("padmin"), json={
            "tenant_id": cid, "display_name": f"Client {cid} (synthetic)",
            "settings": {"default_timezone": "Asia/Kolkata", "default_language": "en",
                         "approval_policy": "single_independent"},
            "brands": [{"brand_id": f"{cid}-one", "name": "Brand one",
                        "settings": {"language": "hi-IN", "tone": "calm"}},
                       {"brand_id": f"{cid}-two", "name": "Brand two", "regulated": i == 0}],
            "spend_limit_microcredits": 1_000_000})
        assert r.status_code == 201, r.text
        act = c.post(f"/sandbox/v1/platform/clients/{cid}/status", headers=H("padmin"),
                     json={"status": "active", "reason": "onboarding complete", "expected_version": r.json()["version"]})
        assert act.status_code == 200, act.text
        for b in (f"{cid}-one", f"{cid}-two"):
            for n in range(2):
                out["accounts"][f"{b}:wa{n}"] = _acct(c, cid, b, "whatsapp", f"{b}-wa-{n}",
                                                      credential_ref=f"vault://bn/{cid}/{b}/wa-{n}",
                                                      budget_microcredits=100_000)
            out["accounts"][f"{b}:yt"] = _acct(c, cid, b, "youtube", f"{b}-yt", approved_formats=["youtube_short"])
        # team: the first admin bootstraps itself (roles it holds), then the others
        for actor, roles, brand in ((f"{cid}-admin", ["tenant_admin"], None),
                                    (f"{cid}-admin2", ["tenant_admin"], None),
                                    (f"{cid}-author", ["brand_editor", "publisher"], None),
                                    (f"{cid}-one-bauthor", ["brand_editor", "publisher"], f"{cid}-one"),
                                    (f"{cid}-viewer", ["client_viewer"], None)):
            m = c.post(U(cid, "/team"), headers=H(f"{cid}:admin"),
                       json={"actor_id": actor, "display_name": actor.replace("-", " "), "roles": roles,
                             "brand_id": brand})
            assert m.status_code == 201, m.text
    return out


# ---- pure rules --------------------------------------------------------------------------------------------------
def test_team_role_rules_are_closed():
    assert "platform_admin" not in TEAM_ROLES and "agent" not in TEAM_ROLES and "automation_runner" not in TEAM_ROLES
    for roles, brand, code in ((["platform_admin"], None, "ROLE_NOT_ALLOWED"),
                               (["automation_runner"], None, "ROLE_NOT_ALLOWED"),
                               (["tenant_admin", "billing_approver"], None, "ADMIN_APPROVER_SEPARATION"),
                               (["client_viewer", "publisher"], None, "VALIDATION_FAILED"),
                               (["tenant_admin"], "b", "ADMIN_SCOPE_REQUIRED"),
                               (["tenant_admin", "sandbox_approver"], None, "ADMIN_APPROVER_SEPARATION"),
                               ([], None, "VALIDATION_FAILED")):
        with pytest.raises(ClientError) as e:
            check_roles(roles, brand)
        assert e.value.code == code
    assert check_roles(["publisher", "brand_editor"], "b") == ["brand_editor", "publisher"]
    assert check_roles(["billing_approver"], None) == ["billing_approver"]
    from brain_nexus.core.client_insights import media_kind

    assert [media_kind("image", "image/png"), media_kind("unknown", "text/vtt"), media_kind("unknown", None)] == [
        "image", "subtitle", "document"]


# ---- team -----------------------------------------------------------------------------------------------------
def test_team_list_shape_and_scope(c, world):
    t = c.get(U("m38-alpha", "/team"), headers=H("m38-alpha:viewer"))
    assert t.json()["items"][0]["created_at"].endswith("Z")
    assert t.status_code == 200, t.text
    body = t.json()
    assert body["total"] == 5 == len(body["items"])
    m = next(x for x in body["items"] if x["actor_id"] == "m38-alpha-one-bauthor")
    # Mission 39 lane H widened the roster shape (account scope + lifecycle reason); still no user_id or secrets
    assert set(m) == {"actor_id", "display_name", "roles", "brand_id", "status", "version", "created_at",
                      "updated_at", "account_ids", "status_reason", "access_mode", "include_new_brands", "access_expires_at"}  # Mission 45
    assert m["account_ids"] is None and m["status_reason"] is None  # None = not account-restricted
    assert m["roles"] == ["brand_editor", "publisher"] and m["brand_id"] == "m38-alpha-one" and m["status"] == "active"
    two = c.get(U("m38-alpha", "/team"), headers=H("m38-alpha-two:bviewer")).json()
    assert "m38-alpha-one-bauthor" not in {x["actor_id"] for x in two["items"]}  # other brand's member hidden


def test_team_writes_need_client_admin_and_refuse_escalation(c, world):
    body = {"actor_id": "m38-alpha-new", "display_name": "New", "roles": ["publisher"], "brand_id": None}
    assert c.post(U("m38-alpha", "/team"), headers=H("m38-alpha:viewer"), json=body).status_code == 403
    r = c.post(U("m38-alpha", "/team"), headers=H("m38-alpha:author"), json=body)
    assert r.status_code == 403 and r.json()["error_code"] == "CLIENT_ADMIN_REQUIRED"
    r = c.post(U("m38-alpha", "/team"), headers=H("m38-beta:admin"), json=body)
    assert r.status_code == 403 and r.json()["error_code"] == "SCOPE_DENIED"
    r = c.post(U("m38-alpha", "/team"), headers=H("m38-alpha:admin"), json={**body, "roles": ["platform_admin"]})
    assert r.status_code == 422 and r.json()["error_code"] == "ROLE_NOT_ALLOWED"
    r = c.post(U("m38-alpha", "/team"), headers=H("m38-alpha:admin"), json={**body, "brand_id": "m38-beta-one"})
    assert r.status_code == 404  # another client's brand does not exist here
    dup = c.post(U("m38-alpha", "/team"), headers=H("m38-alpha:admin"),
                 json={**body, "actor_id": "m38-alpha-author"})
    assert dup.status_code == 409 and dup.json()["error_code"] == "MEMBER_EXISTS"
    me = next(x for x in c.get(U("m38-alpha", "/team"), headers=H("m38-alpha:admin")).json()["items"]
              if x["actor_id"] == "m38-alpha-admin")
    r = c.patch(U("m38-alpha", "/team/m38-alpha-admin"), headers=H("m38-alpha:admin"),
                json={"expected_version": me["version"], "roles": ["tenant_admin", "publisher"]})
    assert r.status_code == 403 and r.json()["error_code"] == "SELF_ESCALATION"
    r = c.patch(U("m38-alpha", "/team/m38-alpha-viewer"), headers=H("m38-alpha:admin"),
                json={"expected_version": 99, "status": "disabled"})
    assert r.json()["error_code"] == "VERSION_CONFLICT"
    r = c.patch(U("m38-alpha", "/team/m38-alpha-ghost"), headers=H("m38-alpha:admin"),
                json={"expected_version": 0, "status": "disabled"})
    assert r.status_code == 404 and r.json()["error_code"] == "MEMBER_NOT_FOUND"
    # a self-created row may only hold roles the caller already holds (checked before anything is written)
    r = c.post(U("m38-gamma", "/team"), headers=H("m38-gamma:admin2"),
               json={"actor_id": "m38-gamma-admin2", "display_name": "x", "roles": ["tenant_admin", "viewer"]})
    assert r.status_code == 403 and r.json()["error_code"] == "SELF_ESCALATION"


def test_last_admin_cannot_be_removed(c, world):
    cid = "m38-beta"
    team = {x["actor_id"]: x for x in c.get(U(cid, "/team"), headers=H(f"{cid}:admin")).json()["items"]}
    r = c.patch(U(cid, f"/team/{cid}-admin2"), headers=H(f"{cid}:admin"),
                json={"expected_version": team[f"{cid}-admin2"]["version"], "roles": ["viewer"]})
    assert r.status_code == 200 and r.json()["roles"] == ["viewer"] and r.json()["version"] == 1
    me = team[f"{cid}-admin"]
    # self-disable (a pure narrowing, so not an escalation) and a demotion by the platform admin both hit LAST_ADMIN
    for who, change in (((f"{cid}:admin"), {"status": "disabled"}), ("padmin", {"roles": ["viewer"]})):
        r = c.patch(U(cid, f"/team/{cid}-admin"), headers=H(who),
                    json={"expected_version": me["version"], **change})
        assert r.status_code == 409 and r.json()["error_code"] == "LAST_ADMIN", r.text
    r = c.patch(U(cid, f"/team/{cid}-admin"), headers=H(f"{cid}:admin"),
                json={"expected_version": me["version"], "roles": ["viewer"]})
    assert r.json()["error_code"] == "SELF_ESCALATION"  # swapping in a role it does not hold is refused first
    r = c.patch(U(cid, f"/team/{cid}-admin"), headers=H("padmin"),
                json={"expected_version": me["version"], "status": "disabled"})
    assert r.json()["error_code"] == "LAST_ADMIN"  # nobody, not even a platform admin, empties the roster


def test_roster_overlay_narrows_oidc_sessions_only(c, world, db):
    cid = "m38-alpha"
    # no roster row (Mission 45): an account for the whole client that is no administrator sees nothing until brands are chosen
    r = c.get("/sandbox/v1/accounts", headers=S("alpha-sess"))
    assert r.status_code == 403 and r.json()["error_code"] == "ACCESS_NONE"
    m = c.post(U(cid, "/team"), headers=H(f"{cid}:admin"),
               json={"actor_id": "m38-alpha-sess", "display_name": "Session user", "roles": ["brand_editor",
                                                                                            "viewer"],
                     "brand_id": f"{cid}-two"})
    assert m.status_code == 201, m.text
    r = c.get("/sandbox/v1/accounts", headers=S("alpha-sess"))
    assert r.status_code == 200 and {x["brand_id"] for x in r.json()["items"]} == {f"{cid}-two"}  # pinned
    # publisher was removed by the roster: account writes (tenant_admin/publisher) are now refused
    w = c.post("/sandbox/v1/accounts", headers=S("alpha-sess"),
               json={"brand_id": f"{cid}-two", "platform": "whatsapp", "handle": "sess-new", "display_name": "x"})
    assert w.status_code == 403
    r = c.patch(U(cid, "/team/m38-alpha-sess"), headers=H(f"{cid}:admin"),
                json={"expected_version": m.json()["version"], "status": "disabled"})
    assert r.status_code == 200
    d = c.get("/sandbox/v1/accounts", headers=S("alpha-sess"))
    assert d.status_code == 403 and d.json()["error_code"] == "TEAM_MEMBER_DISABLED"
    # roster required: a session with no row is refused for that client only, also one that is bound to a single brand
    cur = c.get(U("m38-beta"), headers=H("m38-beta:admin")).json()
    assert c.get("/sandbox/v1/accounts", headers=S("beta-sess")).status_code == 200
    u = c.patch(U("m38-beta"), headers=H("m38-beta:admin"),
                json={"expected_version": cur["version"], "settings": {"team_roster_required": True}})
    assert u.status_code == 200, u.text
    r = c.get("/sandbox/v1/accounts", headers=S("beta-sess"))
    assert r.status_code == 403 and r.json()["error_code"] == "TEAM_MEMBER_REQUIRED"
    assert c.get("/sandbox/v1/accounts", headers=H("m38-beta:author")).status_code == 200  # dev tokens: not overlaid
    bad = c.patch(U("m38-beta"), headers=H("m38-beta:admin"),
                  json={"expected_version": u.json()["version"], "settings": {"team_roster_required": "yes"}})
    assert bad.status_code == 422


# ---- brand policies + accounts ------------------------------------------------------------------------------------
def test_brand_policies_are_validated_and_resolved(c, world):
    cid = "m38-gamma"
    pol = c.get(U(cid, f"/brands/{cid}-one/policies"), headers=H(f"{cid}:viewer"))
    assert pol.status_code == 200, pol.text
    p = pol.json()
    assert (p["language"], p["source"]["language"]) == ("hi-IN", "brand")
    assert (p["timezone"], p["source"]["timezone"]) == ("Asia/Kolkata", "client")
    assert p["approval_policy"] == "single_independent" and p["source"]["approval_policy"] == "client"
    b = c.get(U(cid, f"/brands/{cid}-one"), headers=H(f"{cid}:admin")).json()
    for bad in ({"timezone": "Mars/Base"}, {"language": "Hindi!"}, {"approval_policy": "none"},
                {"shell": "x"}, {"tone": "x" * 201}):
        r = c.patch(U(cid, f"/brands/{cid}-one"), headers=H(f"{cid}:admin"),
                    json={"expected_version": b["version"], "settings": bad})
        assert r.status_code == 422, (bad, r.text)
    r = c.patch(U(cid, f"/brands/{cid}-one"), headers=H(f"{cid}:admin"),
                json={"expected_version": b["version"], "settings": {"approval_policy": "dual_independent",
                                                                      "timezone": "Europe/London", "tone": ""}})
    assert r.status_code == 200, r.text
    assert "tone" not in r.json()["settings"]  # "" clears
    p = c.get(U(cid, f"/brands/{cid}-one/policies"), headers=H(f"{cid}:admin")).json()
    assert p["approval_policy"] == "dual_independent" and p["source"]["timezone"] == "brand"
    assert p["tone"] is None and p["source"]["tone"] == "not_set"
    assert c.get(U(cid, f"/brands/{cid}-one/policies"), headers=H("m38-alpha:admin")).status_code == 403
    assert c.get(U(cid, f"/brands/{cid}-two/policies"), headers=H(f"{cid}-one:bauthor")).status_code == 403


def test_multiple_accounts_per_brand_and_account_suspension(c, world):
    cid = "m38-gamma"
    per = c.get(f"/sandbox/v1/accounts?brand_id={cid}-two", headers=H(f"{cid}:admin")).json()
    assert per["total"] == 3 and {x["platform"] for x in per["items"]} == {"whatsapp", "youtube"}
    a = _connect(c, cid, world["accounts"][f"{cid}-two:wa1"])
    bad = c.post(f"/sandbox/v1/accounts/{world['accounts'][f'{cid}-two:yt']['account_id']}/status",
                 headers=H(f"{cid}:admin"), json={"status": "suspended", "expected_version": 0, "reason": "x y z"})
    assert bad.status_code == 409 and bad.json()["error_code"] == "INVALID_TRANSITION"
    s = c.post(f"/sandbox/v1/accounts/{a['account_id']}/status", headers=H(f"{cid}:admin"),
               json={"status": "suspended", "expected_version": a["version"], "reason": "client asked to pause"})
    assert s.status_code == 200 and s.json()["status"] == "suspended"
    assert s.json()["authorization_state"] == "authorized_synthetic"  # kept for resumption
    assert c.post(f"/sandbox/v1/accounts/{a['account_id']}/status", headers=H(f"{cid}:viewer"),
                  json={"status": "connected_synthetic", "expected_version": s.json()["version"],
                        "reason": "viewer"}).status_code == 403
    rs = c.post(f"/sandbox/v1/accounts/{a['account_id']}/status", headers=H(f"{cid}:admin"),
                json={"status": "connected_synthetic", "expected_version": s.json()["version"], "reason": "resume"})
    assert rs.status_code == 200 and rs.json()["status"] == "connected_synthetic"
    notes = c.get(U(cid, "/notifications"), headers=H(f"{cid}:admin")).json()["items"]
    kinds = [n["kind"] for n in notes if n["subject_id"] == a["account_id"]]
    assert "account.suspended" in kinds and "account.connected_synthetic" in kinds
    sus = next(n for n in notes if n["kind"] == "account.suspended" and n["subject_id"] == a["account_id"])
    assert sus["severity"] == "warning" and sus["brand_id"] == f"{cid}-two" and sus["subject_type"] == "social_account"
    one = c.get(U(cid, "/notifications"), headers=H(f"{cid}-one:bviewer")).json()["items"]
    assert all(n["brand_id"] in (None, f"{cid}-one") for n in one)
    assert a["account_id"] not in {n["subject_id"] for n in one}  # other brand's notification hidden


# ---- execution, notifications, budget, analytics, audit -------------------------------------------------------------
def _approved(c, cid, brand, acct):
    r = c.post("/sandbox/v1/automations", headers=H(f"{cid}:author"),
               json={"brand_id": brand, "name": f"{cid} daily", "template_id": "whatsapp_educational",
                     "settings": {"account_ids": [acct]}})
    assert r.status_code == 201, r.text
    aid = r.json()["automation_id"]
    assert c.post(f"/sandbox/v1/automations/{aid}/versions/1/validate", headers=H(f"{cid}:author")).json()["valid"]
    ap = c.post(f"/sandbox/v1/automations/{aid}/versions/1/approve", headers=H(f"{cid}:approver"),
                json={"note": "independent synthetic review"})
    assert ap.status_code == 200, ap.text
    st = c.post(f"/sandbox/v1/automations/{aid}/status", headers=H(f"{cid}:author"),
                json={"status": "active", "expected_version": ap.json()["version"]})
    assert st.status_code == 200, st.text
    return aid


@pytest.fixture(scope="module")
def executed(c, world, admin_engine):
    """Each client: configure automation -> synthetic schedule -> scheduler tick -> content reaches review."""
    with admin_engine.begin() as conn:
        before = {"real": conn.execute(text("SELECT count(*) FROM provider_requests WHERE NOT synthetic"
                                            " OR provider_id <> 'mock'")).scalar_one(),
                  "pub": conn.execute(text("SELECT count(*) FROM publish_records")).scalar_one()}
    out = {"before": before, "auto": {}, "runs": {}}
    for cid in CL:
        acct = _connect(c, cid, world["accounts"][f"{cid}-one:wa0"])["account_id"]
        aid = _approved(c, cid, f"{cid}-one", acct)
        sch = c.post(f"/sandbox/v1/automations/{aid}/schedules", headers=H(f"{cid}:author"),
                     json={"kind": "daily", "spec": {"times": ["09:00"]}, "timezone": "Asia/Kolkata",
                           "account_id": acct})
        assert sch.status_code == 201, sch.text
        due = datetime.fromisoformat(sch.json()["next_run_at"].replace("Z", "+00:00")) + timedelta(minutes=1)
        t = c.post("/sandbox/v1/automations/scheduler/tick", headers=H(f"{cid}-one:runner"),
                   json={"now": due.isoformat(), "execute": True})
        assert t.status_code == 200 and t.json()["refused"] is None and len(t.json()["executed"]) == 1, t.text
        out["auto"][cid] = (aid, acct)
        out["runs"][cid] = c.get("/sandbox/v1/automations/runs", headers=H(f"{cid}:viewer")).json()["items"]
    return out


def test_analytics_counts_and_not_reported(c, executed):
    month = datetime.now().strftime("%Y-%m")
    for cid in CL:
        r = c.get(U(cid, f"/analytics?month={month}"), headers=H(f"{cid}:viewer"))
        assert r.status_code == 200, r.text
        a = r.json()
        assert a["month"] == month and [b["brand_id"] for b in a["brands"]] == [f"{cid}-one", f"{cid}-two"]
        one, two = a["brands"]
        runs = executed["runs"][cid]
        assert one["runs"]["total"] == len(runs) >= 1
        assert one["runs"]["held"] == sum(1 for x in runs if x["status"] in ("held", "awaiting_approval"))
        assert one["content_packages"] >= 1
        # brand two never ran anything: not reported, never 0
        assert two["runs"] == {"total": None, "succeeded": None, "failed": None, "held": None}
        assert two["content_packages"] is None and two["provider_requests"] == {"mock": None, "real": None}
        assert a["totals"]["runs"]["total"] == one["runs"]["total"]
        assert one["provider_requests"]["real"] in (0, None)
    empty = c.get(U("m38-alpha", "/analytics?month=2020-01"), headers=H("m38-alpha:admin")).json()
    assert all(b["runs"]["total"] is None for b in empty["brands"]) and empty["totals"]["runs"]["total"] is None
    assert empty["totals"]["content_packages"] is None
    assert c.get(U("m38-alpha", "/analytics?month=2026-13"), headers=H("m38-alpha:admin")).status_code == 422
    b = c.get(U("m38-alpha", "/analytics"), headers=H("m38-alpha-two:bviewer")).json()
    assert [x["brand_id"] for x in b["brands"]] == ["m38-alpha-two"]


def test_run_failed_and_held_notifications_trigger(c, executed, db):
    cid = "m38-alpha"
    rid = executed["runs"][cid][0]["run_id"]
    with db.scoped(cid) as conn:  # simulate the executor's terminal states at the DB (the trigger is the emitter)
        conn.execute(text("UPDATE automation_runs SET status='held' WHERE run_id=:r"), {"r": uuid.UUID(rid)})
        conn.execute(text("UPDATE automation_runs SET status='failed', error_code='SYNTHETIC_FAILURE'"
                          " WHERE run_id=:r"), {"r": uuid.UUID(rid)})
        conn.execute(text("UPDATE automation_runs SET status='held' WHERE run_id=:r"), {"r": uuid.UUID(rid)})
    notes = [n for n in c.get(U(cid, "/notifications?limit=200"), headers=H(f"{cid}:admin")).json()["items"]
             if n["subject_id"] == rid]
    kinds = sorted(n["kind"] for n in notes)
    assert kinds == ["automation.run_failed", "automation.run_held"]  # deduplicated per run + status
    failed = next(n for n in notes if n["kind"] == "automation.run_failed")
    assert failed["severity"] == "critical" and "SYNTHETIC_FAILURE" in failed["detail"]
    assert failed["brand_id"] == f"{cid}-one"
    other = c.get(U("m38-beta", "/notifications?limit=200"), headers=H("m38-beta:admin")).json()["items"]
    assert rid not in {n["subject_id"] for n in other}


def test_budget_threshold_notification(c, executed):
    cid = "m38-gamma"
    aid, acct = executed["auto"][cid]
    est = executed["runs"][cid][0]["estimated_cost_microcredits"]
    assert est and est > 0
    cur = c.get(U(cid), headers=H("padmin")).json()["entitlements"]
    limit = int(est * 2 * 100 / 85)  # after a second run the reserved ceilings are ~85 % of the limit
    r = c.put(f"/sandbox/v1/platform/clients/{cid}/limits", headers=H("padmin"),
              json={"expected_version": cur["version"], "spend_limit_microcredits": limit})
    assert r.status_code == 200, r.text
    run = c.post(f"/sandbox/v1/automations/{aid}/runs", headers=H(f"{cid}-one:bauthor", idem=True),
                 json={"trigger": "manual", "account_id": acct})
    assert run.status_code == 202, run.text
    notes = c.get(U(cid, "/notifications?unread=true"), headers=H(f"{cid}:admin")).json()["items"]
    bud = [n for n in notes if n["kind"] == "budget.threshold"]
    assert [n["severity"] for n in bud] == ["warning"] and "80%" in bud[0]["title"]
    assert bud[0]["brand_id"] is None and bud[0]["subject_type"] == "client"


def test_notifications_read_rules(c, executed):
    cid = "m38-gamma"
    feed = c.get(U(cid, "/notifications?unread=true&limit=1"), headers=H(f"{cid}:viewer"))
    assert feed.status_code == 200 and len(feed.json()["items"]) == 1 and feed.json()["total"] >= 1
    n = feed.json()["items"][0]
    nid = n["notification_id"]
    assert c.post(U(cid, f"/notifications/{nid}/read"), headers=H(f"{cid}:viewer")).status_code == 403
    assert c.post(U("m38-alpha", f"/notifications/{nid}/read"), headers=H("m38-alpha:admin")).status_code == 404
    assert c.post(U(cid, f"/notifications/{nid}/read"), headers=H("m38-alpha:admin")).status_code == 403
    assert c.get(U(cid, "/notifications"), headers=H("m38-beta:viewer")).status_code == 403
    r = c.post(U(cid, f"/notifications/{nid}/read"), headers=H(f"{cid}:admin"))
    assert r.status_code == 200 and r.json()["read_at"] is not None
    again = c.post(U(cid, f"/notifications/{nid}/read"), headers=H(f"{cid}:admin"))
    assert again.json()["read_at"] == r.json()["read_at"]  # idempotent, set once
    unread = c.get(U(cid, "/notifications?unread=true&limit=200"), headers=H(f"{cid}:admin")).json()["items"]
    assert nid not in {x["notification_id"] for x in unread}
    assert c.post(U(cid, "/notifications/not-a-uuid/read"), headers=H(f"{cid}:admin")).status_code == 404


def test_audit_history_is_own_chain_without_payloads(c, executed):
    cid = "m38-alpha"
    r = c.get(U(cid, "/audit?limit=200"), headers=H(f"{cid}:admin"))
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["total"] >= len(a["items"]) > 0
    seqs = [x["seq"] for x in a["items"]]
    assert seqs == sorted(seqs, reverse=True)
    assert all(set(x) == {"seq", "action", "actor_id", "subject_type", "subject_id", "brand_id", "created_at"}
               for x in a["items"])
    actions = {x["action"] for x in a["items"]}
    assert {"client.created", "client.active", "team.member_added", "account.created"} <= actions
    assert "vault://" not in r.text and "credential_ref" not in r.text
    t = c.get(U(cid, "/audit?action=team."), headers=H(f"{cid}:viewer")).json()
    assert t["total"] >= 5 and all(x["action"].startswith("team.") for x in t["items"])
    exact = c.get(U(cid, "/audit?action=client.created"), headers=H(f"{cid}:admin")).json()
    assert exact["total"] == 1 and exact["items"][0]["actor_id"] == "m38-platform-admin"
    assert c.get(U(cid, "/audit?action=DROP%20TABLE"), headers=H(f"{cid}:admin")).status_code == 422
    b = c.get(U(cid, "/audit?limit=200"), headers=H(f"{cid}-two:bviewer")).json()
    assert b["items"] and all(x["brand_id"] == f"{cid}-two" for x in b["items"])
    assert c.get(U(cid, "/audit"), headers=H("m38-beta:admin")).status_code == 403
    assert c.get(U(cid, "/audit"), headers=H(f"{cid}-one:runner")).status_code == 403  # machine principal


def test_media_library_is_brand_scoped(c, executed):
    cid = "m38-beta"
    up = c.post(f"/sandbox/v1/creative/assets?brand_id={cid}-two&label=logo", headers=H(f"{cid}-two:bauthor"),
                content=b"synthetic brand two asset " + uuid.uuid4().bytes)
    assert up.status_code == 201, up.text
    sha = up.json()["sha256"]
    lib = c.get(U(cid, "/media?limit=200"), headers=H(f"{cid}:viewer"))
    assert lib.status_code == 200, lib.text
    items = {(x["brand_id"], x["sha256"]): x for x in lib.json()["items"]}
    mine = items[(f"{cid}-two", sha)]
    assert set(mine) == {"sha256", "kind", "mime", "bytes", "brand_id", "created_at", "source", "synthetic", "run_id"}
    assert mine["source"] == "upload" and mine["run_id"] is None and mine["bytes"] > 0
    assert mine["kind"] == "document"  # opaque bytes: not image/video/audio, no subtitle mime
    assert mine["created_at"].endswith("Z") and len(mine["created_at"]) == 24  # UTC, milliseconds
    one = c.get(U(cid, "/media?limit=200"), headers=H(f"{cid}-one:bviewer")).json()
    assert sha not in {x["sha256"] for x in one["items"]} and all(x["brand_id"] == f"{cid}-one" for x in one["items"])
    assert c.get(U(cid, f"/media?brand_id={cid}-two"), headers=H(f"{cid}-one:bviewer")).status_code == 403
    assert c.get(U(cid, "/media"), headers=H("m38-alpha:admin")).status_code == 403
    assert c.get(U(cid, "/media?kind=exe"), headers=H(f"{cid}:admin")).status_code == 422
    f = c.get(U(cid, f"/media?brand_id={cid}-two&kind={mine['kind']}"), headers=H(f"{cid}:admin")).json()
    assert sha in {x["sha256"] for x in f["items"]}


# ---- suspension: read-only client, notifications, others unaffected --------------------------------------------------
def test_suspended_client_is_read_only_and_notified(c, executed, admin_engine):
    cid = "m38-beta"
    cur = c.get(U(cid), headers=H("padmin")).json()
    s = c.post(f"/sandbox/v1/platform/clients/{cid}/status", headers=H("padmin"),
               json={"status": "suspended", "reason": "synthetic suspension drill", "expected_version": cur["version"]})
    assert s.status_code == 200, s.text
    try:
        for path in ("/team", "/notifications", "/audit", "/media", "/analytics", f"/brands/{cid}-one/policies"):
            assert c.get(U(cid, path), headers=H(f"{cid}:viewer")).status_code == 200, path
        aid, acct = executed["auto"][cid]
        run = c.post(f"/sandbox/v1/automations/{aid}/runs", headers=H(f"{cid}-one:bauthor", idem=True),
                     json={"trigger": "manual", "account_id": acct})
        assert run.status_code == 403 and run.json()["error_code"] == "CLIENT_SUSPENDED"
        tick = c.post("/sandbox/v1/automations/scheduler/tick", headers=H(f"{cid}-one:runner"), json={"execute": True})
        assert tick.json()["refused"] == "CLIENT_SUSPENDED"
        add = c.post(U(cid, "/team"), headers=H(f"{cid}:admin"),
                     json={"actor_id": f"{cid}-late", "display_name": "Late", "roles": ["viewer"]})
        assert add.status_code == 403 and add.json()["error_code"] == "CLIENT_SUSPENDED"
        team = {x["actor_id"]: x for x in c.get(U(cid, "/team"), headers=H(f"{cid}:admin")).json()["items"]}
        dis = c.patch(U(cid, f"/team/{cid}-author"), headers=H(f"{cid}:admin"),
                      json={"expected_version": team[f"{cid}-author"]["version"], "status": "disabled"})
        assert dis.status_code == 200  # narrowing/disabling stays possible (security response)
        back = c.patch(U(cid, f"/team/{cid}-author"), headers=H(f"{cid}:admin"),
                       json={"expected_version": dis.json()["version"], "status": "active"})
        assert back.status_code == 403 and back.json()["error_code"] == "CLIENT_SUSPENDED"
        # other clients keep working
        g = c.get(U("m38-gamma", "/analytics"), headers=H("m38-gamma:admin"))
        assert g.status_code == 200
    finally:
        cur = c.get(U(cid), headers=H("padmin")).json()
        r = c.post(f"/sandbox/v1/platform/clients/{cid}/status", headers=H("padmin"),
                   json={"status": "active", "reason": "drill over", "expected_version": cur["version"]})
        assert r.status_code == 200, r.text
    notes = c.get(U(cid, "/notifications?limit=200"), headers=H(f"{cid}:viewer")).json()["items"]
    sus = next(n for n in notes if n["kind"] == "client.suspended")
    re = next(n for n in notes if n["kind"] == "client.reactivated")
    assert sus["severity"] == "critical" and sus["brand_id"] is None and "synthetic suspension drill" in sus["detail"]
    assert re["severity"] == "info"
    assert not any(n["kind"] == "client.suspended" for n in
                   c.get(U("m38-gamma", "/notifications?limit=200"), headers=H("m38-gamma:admin")).json()["items"])
    life = c.get(U(cid, "/audit?action=client.suspended"), headers=H(f"{cid}:admin")).json()
    assert life["total"] == 1


def test_cross_client_denied_on_every_new_endpoint(c, executed):
    for path in ("/team", "/notifications", "/audit", "/media", "/analytics", "/brands/m38-alpha-one/policies"):
        for who in ("m38-beta:admin", "m38-beta:viewer", "m38-beta-one:bauthor"):
            r = c.get(U("m38-alpha", path), headers=H(who))
            assert r.status_code == 403, (path, who, r.text)
    assert c.post(U("m38-alpha", "/team"), headers=H("m38-beta:admin"),
                  json={"actor_id": "x-y", "display_name": "x", "roles": ["viewer"]}).status_code == 403
    assert c.patch(U("m38-alpha", "/team/m38-alpha-viewer"), headers=H("m38-beta:admin"),
                   json={"expected_version": 0, "status": "disabled"}).status_code == 403
    # a viewer never writes
    assert c.patch(U("m38-alpha", "/team/m38-alpha-viewer"), headers=H("m38-alpha:viewer"),
                   json={"expected_version": 0, "status": "disabled"}).status_code == 403
    # the platform admin reads any client's views (narrow, audited elsewhere)
    assert c.get(U("m38-alpha", "/team"), headers=H("padmin")).status_code == 200
    assert c.get(U("m38-alpha", "/audit"), headers=H("padmin")).status_code == 200


def test_db_pins_and_nothing_real(c, executed, admin_engine, db):
    with db.scoped("m38-alpha") as conn:
        assert conn.execute(text("SELECT count(*) FROM client_team_members WHERE tenant_id <> 'm38-alpha'")).scalar() == 0
        assert conn.execute(text("SELECT count(*) FROM client_notifications WHERE tenant_id <> 'm38-alpha'")
                            ).scalar() == 0
    from sqlalchemy.exc import DBAPIError

    for sql in ("UPDATE client_notifications SET title='x' WHERE tenant_id='m38-alpha'",
                "DELETE FROM client_notifications WHERE tenant_id='m38-alpha'",
                "UPDATE client_team_members SET roles=ARRAY['platform_admin'] WHERE tenant_id='m38-alpha'"):
        with pytest.raises(DBAPIError):
            with admin_engine.begin() as conn:
                conn.execute(text(sql))
    with admin_engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM provider_requests WHERE NOT synthetic"
                                 " OR provider_id <> 'mock'")).scalar_one() == executed["before"]["real"]
        assert conn.execute(text("SELECT count(*) FROM publish_records")).scalar_one() == executed["before"]["pub"]


# ---- lane A integration hooks ----------------------------------------------------------------------------------
def test_cascade_sync_never_blocks(monkeypatch):
    from brain_nexus.core.schedule_sync import sync_after_cascade
    from brain_nexus.workflows.automation.store import AutomationStore

    assert sync_after_cascade(None, None, "t", []) == "skipped"
    calls = []
    monkeypatch.setattr(AutomationStore, "_sync", lambda self, t, ids: calls.append((t, ids)), raising=False)
    assert sync_after_cascade(None, None, "t", ["s1"]) == "synced" and calls == [("t", ["s1"])]

    def down(self, t, ids):
        raise ConnectionError("temporal unreachable")

    monkeypatch.setattr(AutomationStore, "_sync", down, raising=False)
    assert sync_after_cascade(None, None, "t", ["s1"]) == "failed"  # logged, never raised


def test_escalation_hook_writes_one_notification(c, executed, db, monkeypatch):
    from brain_nexus.core import notifications as N
    from brain_nexus.workflows.automation import store

    monkeypatch.setattr(store, "ESCALATION_HOOKS", [], raising=False)
    assert N.register_escalation_hook() and N.register_escalation_hook()
    assert store.ESCALATION_HOOKS == [N.escalation_hook]  # idempotent
    sid = str(uuid.uuid4())
    detail = {"consecutive_failures": 3, "last_error_code": "EXECUTION_ERROR", "last_run_id": "r-1"}
    for _ in range(2):
        with db.scoped("m38-gamma") as conn:
            N.escalation_hook(conn, "m38-gamma", "m38-gamma-one", sid, detail)
    with pytest.raises(N.NotificationError):
        with db.scoped("m38-gamma") as conn:
            N.notify(conn, "m38-alpha", "schedule.escalated", "critical", "x")  # wrong tenant claim: refused
    notes = [n for n in c.get(U("m38-gamma", "/notifications?limit=200"), headers=H("m38-gamma:admin")).json()["items"]
             if n["subject_id"] == sid]
    assert len(notes) == 1 and notes[0]["severity"] == "critical" and notes[0]["kind"] == "schedule.escalated"
    assert notes[0]["subject_type"] == "automation_schedule" and "EXECUTION_ERROR" in notes[0]["detail"]
