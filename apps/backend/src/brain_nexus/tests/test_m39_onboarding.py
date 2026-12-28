"""Mission 39 lane H: client invitations, member lifecycle, session revocation, brand/account-scoped members and the
suspended-client session rule, driven through the real ``create_app`` with the development loopback OIDC provider
(``scripts/dev_oidc_provider.py``). Every identity is SYNTHETIC; nothing leaves 127.0.0.1; nothing is published.
"""

from __future__ import annotations

import json
import secrets
import sys
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.core.invitations import MAX_FAILED_ATTEMPTS, MAX_REFUSALS_PER_WINDOW, token_digest

SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import dev_oidc_provider as devidp  # noqa: E402

APP_ORIGIN = "https://app.example.test"
REDIRECT = f"{APP_ORIGIN}/auth/callback"
ORIGIN = {"Origin": APP_ORIGIN}
RUN = uuid.uuid4().hex[:6]
OP, CID = "platform-operator", f"m39o{RUN}"
B1, B2 = f"{CID}-one", f"{CID}-two"
ROLE_MAP = {"bn-admins": ["tenant_admin"], "bn-publishers": ["publisher"], "bn-approvers": ["sandbox_approver"],
            "bn-editors": ["brand_editor", "publisher"], "bn-fin": ["financial_reviewer"]}


def _u(name: str, groups: list[str], email: str | None = None, verified: bool = True) -> dict:
    u = {"sub": f"{name}-{RUN}", "groups": groups, "amr": ["pwd", "mfa"], "label": name}
    if email:
        u.update(email=email, email_verified=verified)
    return u


USERS = {
    "ed": _u("ed", ["bn-editors"], f"Editor.{RUN}@M39.Test"),  # mixed case: normalized before comparison
    "acct": _u("acct", ["bn-editors"], f"acct.{RUN}@m39.test"),
    "life": _u("life", ["bn-editors"], f"life.{RUN}@m39.test"),
    "wrong": _u("wrong", ["bn-editors"], f"someone-else.{RUN}@m39.test"),
    "unverified": _u("unverified", ["bn-editors"], f"unv.{RUN}@m39.test", verified=False),
    "noroles": _u("noroles", ["bn-approvers"], f"noroles.{RUN}@m39.test"),
    "locker": _u("locker", ["bn-editors"], f"locker.{RUN}@m39.test"),
    "spammer": _u("spammer", ["bn-editors"], f"spammer.{RUN}@m39.test"),
    "susp": _u("susp", ["bn-editors"], f"susp.{RUN}@m39.test"),
    "subj": _u("subj", ["bn-editors"]),  # no e-mail claim: bound by expected subject
}
TOK = {"padmin": secrets.token_urlsafe(32), "admin": secrets.token_urlsafe(32), "admin2": secrets.token_urlsafe(32)}
TABLE = {TOK["padmin"]: {"actor_id": "m39o-padmin", "roles": ["platform_admin"], "tenant_id": OP, "human": True},
         TOK["admin"]: {"actor_id": f"{CID}-admin", "roles": ["tenant_admin"], "tenant_id": CID, "human": True},
         TOK["admin2"]: {"actor_id": f"{CID}-admin2", "roles": ["tenant_admin"], "tenant_id": CID, "human": True}}


def BH(k: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[k]}", "Idempotency-Key": f"m39o-{uuid.uuid4()}"}


def _ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:600]}"
    return r.json()


def _err(r, status, code):
    assert r.status_code == status and r.json()["error_code"] == code, f"{r.status_code} {r.text[:600]}"


@pytest.fixture(scope="module")
def idp():
    with devidp.DevOidcProvider("127.0.0.1", 0, redirect_uris=(REDIRECT,), post_logout_uris=(f"{APP_ORIGIN}/",),
                                users=USERS) as i:
        yield i


@pytest.fixture(scope="module")
def app(idp, db, settings, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    env = devidp.backend_env(idp.issuer, redirects=(REDIRECT,), post_logout=(f"{APP_ORIGIN}/",))
    env["BN_OIDC_ROLE_MAP"] = json.dumps(ROLE_MAP)
    for k, v in env.items():
        mp.setenv(k, v)
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m39o-runs")))
    yield create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE))
    mp.undo()


def client(app) -> TestClient:
    return TestClient(app, base_url="https://testserver")


@pytest.fixture(scope="module")
def world(app):
    c = client(app)
    cr = _ok(c.post("/sandbox/v1/platform/clients", headers=BH("padmin"), json={
        "tenant_id": CID, "display_name": "M39 onboarding (synthetic)",
        "brands": [{"brand_id": B1, "name": "One"}, {"brand_id": B2, "name": "Two"}]}), 201)
    _ok(c.post(f"/sandbox/v1/platform/clients/{CID}/status", headers=BH("padmin"),
               json={"status": "active", "reason": "onboarded", "expected_version": cr["version"]}))
    accts = {}
    for name, brand in (("a1", B1), ("a2", B1), ("b1", B2)):
        accts[name] = _ok(c.post("/sandbox/v1/accounts", headers=BH("admin"), json={
            "brand_id": brand, "platform": "whatsapp", "handle": f"{CID}-{name}", "display_name": name,
            "timezone": "UTC", "approved_formats": ["whatsapp_text"], "credential_ref": f"vault://bn/{CID}/{name}"}),
            201)["account_id"]
    _ok(c.post(f"/sandbox/v1/clients/{CID}/team", headers=BH("admin"),
               json={"actor_id": f"{CID}-admin", "display_name": "Admin", "roles": ["tenant_admin"]}), 201)
    return {"accts": accts}


def invite(app, user: str, *, roles=("brand_editor", "publisher"), brand=B1, accounts=None, actor=None,
           email: bool = True, subject: bool = False, hours=None) -> dict:
    body = {"actor_id": actor or f"{CID}-{user}-{uuid.uuid4().hex[:4]}", "display_name": f"Synthetic {user}",
            "roles": list(roles), "brand_id": brand}
    if email:
        body["email"] = USERS[user]["email"]
    if subject:
        body["subject"] = USERS[user]["sub"]
    if accounts is not None:
        body["account_ids"] = accounts
    if hours is not None:
        body["expires_in_hours"] = hours
    return _ok(client(app).post(f"/sandbox/v1/clients/{CID}/invitations", headers=BH("admin"), json=body), 201)


def _idp_code(c: TestClient, user: str, start_path: str, body: dict) -> dict:
    r = _ok(c.post(start_path, json=body))
    hop = httpx.get(r["authorization_url"] + f"&login_hint={user}", follow_redirects=False, timeout=5,
                    trust_env=False)
    assert hop.status_code == 302, hop.text
    return {k: v[0] for k, v in parse_qs(urlsplit(hop.headers["location"]).query).items()}


def accept(app, user: str, token: str, c: TestClient | None = None, tenant=CID) -> tuple[TestClient, httpx.Response]:
    c = c or client(app)
    q = _idp_code(c, user, "/sandbox/v1/invitations/accept/start", {"tenant_id": tenant, "redirect_uri": REDIRECT})
    return c, c.post("/sandbox/v1/invitations/accept/complete", headers=ORIGIN, json={
        "tenant_id": tenant, "token": token, "state": q["state"], "code": q["code"], "redirect_uri": REDIRECT})


def login(app, user: str, brand=B1) -> tuple[TestClient, httpx.Response]:
    c = client(app)
    q = _idp_code(c, user, "/auth/v1/login", {"redirect_uri": REDIRECT, "tenant_id": CID, "brand_id": brand,
                                              "property_id": None})
    return c, c.post("/auth/v1/callback", json={"state": q["state"], "code": q["code"], "redirect_uri": REDIRECT})


def member(app, actor: str) -> dict:
    items = _ok(client(app).get(f"/sandbox/v1/clients/{CID}/team", headers=BH("admin")))["items"]
    return next(m for m in items if m["actor_id"] == actor)


def lifecycle(app, actor: str, to: str, key="admin"):
    m = member(app, actor)
    return client(app).post(f"/sandbox/v1/clients/{CID}/team/{actor}/lifecycle", headers=BH(key),
                            json={"to": to, "expected_version": m["version"], "reason": f"synthetic {to}"})


# ---- invitations --------------------------------------------------------------------------------------------
def test_invitation_token_is_returned_once_and_only_its_digest_is_stored(app, world, admin_engine):
    inv = invite(app, "ed")
    tok = inv["token"]
    assert tok.startswith("bninv1.") and len(tok) > 40 and inv["status"] == "pending"
    assert inv["email_normalized"] == USERS["ed"]["email"].lower()
    listed = _ok(client(app).get(f"/sandbox/v1/clients/{CID}/invitations", headers=BH("admin")))["items"]
    assert all("token" not in i and "token_sha256" not in i for i in listed)
    assert member(app, inv["actor_id"])["status"] == "invited"
    with admin_engine.begin() as conn:
        stored = conn.execute(text("SELECT token_sha256 FROM client_invitations WHERE invitation_id=:i"),
                              {"i": uuid.UUID(inv["invitation_id"])}).scalar_one()
        leaked = conn.execute(text("SELECT count(*) FROM audit_log WHERE event::text LIKE :t"),
                              {"t": f"%{tok[7:30]}%"}).scalar_one()
        dumped = conn.execute(text("SELECT count(*) FROM client_invitations WHERE row_to_json(client_invitations)::text"
                                   " LIKE :t"), {"t": f"%{tok[7:30]}%"}).scalar_one()
    assert stored == token_digest(tok) and leaked == 0 and dumped == 0
    # the same actor cannot be invited twice (its roster row exists), whoever asks
    r = client(app).post(f"/sandbox/v1/clients/{CID}/invitations", headers=BH("padmin"),
                         json={"actor_id": inv["actor_id"], "display_name": "x", "roles": ["publisher"],
                               "email": "x@m39.test"})
    _err(r, 409, "MEMBER_EXISTS")
    # admin/approver separation also binds invitations (financial_reviewer is an approval power)
    r = client(app).post(f"/sandbox/v1/clients/{CID}/invitations", headers=BH("admin"), json={
        "actor_id": f"{CID}-bad", "display_name": "x", "roles": ["tenant_admin", "financial_reviewer"],
        "email": "bad@m39.test"})
    _err(r, 422, "ADMIN_APPROVER_SEPARATION")


def test_accept_binds_the_oidc_identity_and_replay_is_refused(app, world, admin_engine):
    inv = invite(app, "ed")
    # the wrong person (verified e-mail that does not match) and an unverified e-mail are refused
    _, r = accept(app, "wrong", inv["token"])
    _err(r, 403, "EMAIL_MISMATCH")
    _, r = accept(app, "unverified", inv["token"])
    _err(r, 403, "EMAIL_NOT_VERIFIED")
    c, r = accept(app, "ed", inv["token"])
    out = _ok(r)
    assert out["session"]["actor_id"] == inv["actor_id"] and set(out["session"]["roles"]) == {"brand_editor",
                                                                                              "publisher"}
    assert out["session"]["scope"] == {"tenant_id": CID, "brand_id": B1, "property_id": None}
    assert _ok(c.get("/auth/v1/session"))["actor_id"] == inv["actor_id"]
    m = member(app, inv["actor_id"])
    assert m["status"] == "active"
    # replay: the same token again (by the same person or anyone else) is refused
    _, r = accept(app, "ed", inv["token"])
    _err(r, 409, "INVITATION_ALREADY_USED")
    _, r = accept(app, "wrong", inv["token"])
    _err(r, 409, "INVITATION_ALREADY_USED")
    with admin_engine.begin() as conn:
        st = conn.execute(text("SELECT status, failed_attempts FROM client_invitations WHERE invitation_id=:i"),
                          {"i": uuid.UUID(inv["invitation_id"])}).mappings().one()
        att = conn.execute(text("SELECT outcome, reason FROM client_invitation_attempts WHERE invitation_id=:i"
                                " ORDER BY created_at"), {"i": uuid.UUID(inv["invitation_id"])}).all()
    assert st["status"] == "accepted" and st["failed_attempts"] == 2
    assert [a[1] for a in att] == ["EMAIL_MISMATCH", "EMAIL_NOT_VERIFIED", "ACCEPTED", "INVITATION_ALREADY_USED",
                                   "INVITATION_ALREADY_USED"]


def test_subject_bound_invitation_and_idp_roles_must_be_asserted(app, world):
    inv = invite(app, "subj", email=False, subject=True)
    _, r = accept(app, "ed", inv["token"])
    _err(r, 403, "IDENTITY_MISMATCH")
    _, r = accept(app, "subj", inv["token"])
    assert _ok(r)["session"]["actor_id"] == inv["actor_id"]
    inv2 = invite(app, "noroles")  # IdP asserts only sandbox_approver; the invitation is for editor roles
    _, r = accept(app, "noroles", inv2["token"])
    _err(r, 403, "IDP_ROLES_MISSING")


def test_revoked_and_unknown_and_expired_invitations(app, world, admin_engine):
    inv = invite(app, "ed")
    c = client(app)
    _err(c.post(f"/sandbox/v1/clients/{CID}/invitations/{inv['invitation_id']}/revoke", headers=BH("admin"),
                json={"expected_version": inv["version"] + 5, "reason": "x"}), 409, "VERSION_CONFLICT")
    rv = _ok(c.post(f"/sandbox/v1/clients/{CID}/invitations/{inv['invitation_id']}/revoke", headers=BH("admin"),
                    json={"expected_version": inv["version"], "reason": "sent to the wrong person"}))
    assert rv["status"] == "revoked" and member(app, inv["actor_id"])["status"] == "removed"
    _, r = accept(app, "ed", inv["token"])
    _err(r, 410, "INVITATION_REVOKED")
    _, r = accept(app, "ed", "bninv1." + secrets.token_urlsafe(32))
    _err(r, 404, "INVITATION_INVALID")
    # an expired invitation (synthetic row with a known token, already past its expiry)
    tok = "bninv1." + secrets.token_urlsafe(32)
    with admin_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO client_invitations (invitation_id, tenant_id, token_sha256, email_normalized, actor_id,"
            " display_name, roles, kind, brand_id, expires_at, created_by, created_at) VALUES (:i, :t, :d, :e, :a,"
            " 'x', ARRAY['publisher'], 'internal', :b, now() - interval '1 hour', 'm39', now() - interval '2 hours')"),
            {"i": uuid.uuid4(), "t": CID, "d": token_digest(tok), "e": USERS["ed"]["email"].lower(),
             "a": f"{CID}-expired-{RUN}", "b": B1})
    _, r = accept(app, "ed", tok)
    _err(r, 410, "INVITATION_EXPIRED")
    _, r = accept(app, "ed", tok)
    _err(r, 410, "INVITATION_EXPIRED")  # now stored as expired
    with pytest.raises(Exception):  # terminal invitations never change again (trigger)
        with admin_engine.begin() as conn:
            conn.execute(text("UPDATE client_invitations SET status='pending', version=version+1 WHERE"
                              " token_sha256=:d"), {"d": token_digest(tok)})


def test_identity_mismatches_lock_the_invitation_and_refusals_are_rate_limited(app, world):
    inv = invite(app, "locker")
    for _ in range(MAX_FAILED_ATTEMPTS):
        _, r = accept(app, "spammer", inv["token"])
        assert r.status_code == 403
    _, r = accept(app, "locker", inv["token"])  # even the right person: the invitation is locked
    _err(r, 423, "INVITATION_LOCKED")
    # the spammer has MAX_FAILED_ATTEMPTS refusals; keep failing on unknown tokens until the per-identity limit
    for _ in range(MAX_REFUSALS_PER_WINDOW - MAX_FAILED_ATTEMPTS):
        _, r = accept(app, "spammer", "bninv1." + secrets.token_urlsafe(32))
        assert r.status_code == 404
    other = invite(app, "spammer")
    _, r = accept(app, "spammer", other["token"])  # a valid invitation, but this identity is rate limited
    _err(r, 429, "INVITE_RATE_LIMITED")


# ---- lifecycle + sessions -------------------------------------------------------------------------------------
def test_member_lifecycle_revokes_sessions_and_memberships(app, world, admin_engine):
    inv = invite(app, "life")
    c, r = accept(app, "life", inv["token"])
    _ok(r)
    actor = inv["actor_id"]
    assert _ok(c.get("/sandbox/v1/approvals"))["items"] is not None
    _err(lifecycle(app, actor, "active"), 409, "INVALID_TRANSITION")
    susp = _ok(lifecycle(app, actor, "suspended"))
    assert susp["status"] == "suspended" and susp["effects"]["revoked_sessions"] >= 1
    assert c.get("/sandbox/v1/approvals").status_code == 401  # the old session is gone
    c2, r = login(app, "life")
    _ok(r)  # the membership still exists, but the suspended roster member is refused on every request
    _err(c2.get("/sandbox/v1/approvals"), 403, "TEAM_MEMBER_SUSPENDED")
    _ok(lifecycle(app, actor, "active"))
    c3, r = login(app, "life")
    _ok(r)
    assert c3.get("/sandbox/v1/approvals").status_code == 200
    rem = _ok(lifecycle(app, actor, "removed"))
    assert rem["effects"]["revoked_memberships"] == 1 and rem["effects"]["revoked_sessions"] >= 1
    assert c3.get("/sandbox/v1/approvals").status_code == 401  # removed member's old session
    _, r = login(app, "life")
    assert r.status_code == 403 and r.json()["reason"] == "NO_MEMBERSHIP"
    _err(lifecycle(app, actor, "active"), 409, "INVALID_TRANSITION")  # removed is terminal
    ev = _ok(client(app).get(f"/sandbox/v1/clients/{CID}/team/{actor}/events", headers=BH("admin")))["items"]
    assert [(e["from_status"], e["to_status"]) for e in ev] == [
        (None, "invited"), ("invited", "active"), ("active", "suspended"), ("suspended", "active"),
        ("active", "removed")]
    with admin_engine.begin() as conn:
        n = conn.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id=:t AND"
                              " event->'envelope'->>'event_type' IN ('team.member_suspended','team.member_removed',"
                              "'team.member_active')"), {"t": CID}).scalar()
    assert n >= 3


def test_last_admin_and_stale_versions_are_protected(app, world):
    _err(lifecycle(app, f"{CID}-admin", "suspended"), 409, "LAST_ADMIN")
    m = member(app, f"{CID}-admin")
    r = client(app).post(f"/sandbox/v1/clients/{CID}/team/{CID}-admin/lifecycle", headers=BH("admin"),
                         json={"to": "removed", "expected_version": m["version"] + 1, "reason": "x"})
    _err(r, 409, "VERSION_CONFLICT")


# ---- brand / account scope ------------------------------------------------------------------------------------
def test_account_scoped_member_is_confined_to_its_accounts_and_brand(app, world):
    a1, a2, b1 = world["accts"]["a1"], world["accts"]["a2"], world["accts"]["b1"]
    inv = invite(app, "acct", accounts=[a1])
    c, r = accept(app, "acct", inv["token"])
    _ok(r)
    listed = _ok(c.get("/sandbox/v1/accounts"))["items"]
    assert [a["account_id"] for a in listed] == [a1]
    assert c.get(f"/sandbox/v1/accounts/{a1}").status_code == 200
    _err(c.get(f"/sandbox/v1/accounts/{a2}"), 404, "NOT_FOUND")  # same brand, other account
    _err(c.get(f"/sandbox/v1/accounts/{b1}"), 404, "NOT_FOUND")  # other brand
    acc2 = _ok(client(app).get(f"/sandbox/v1/accounts/{a2}", headers=BH("admin")))
    _err(c.patch(f"/sandbox/v1/accounts/{a2}", headers=ORIGIN,
                 json={"expected_version": acc2["version"], "display_name": "hijack"}), 404, "NOT_FOUND")
    _err(c.post(f"/sandbox/v1/accounts/{a2}/status", headers=ORIGIN,
                json={"status": "disabled", "expected_version": acc2["version"], "reason": "scope probe"}), 404, "NOT_FOUND")
    _err(c.post("/sandbox/v1/accounts", headers=ORIGIN, json={
        "brand_id": B1, "platform": "whatsapp", "handle": f"{CID}-new", "display_name": "n", "timezone": "UTC",
        "approved_formats": ["whatsapp_text"]}), 403, "ACCOUNT_SCOPE_DENIED")
    _err(c.get("/sandbox/v1/accounts", params={"brand_id": B2}), 403, "SCOPE_DENIED")
    r = c.post("/sandbox/v1/automations", headers={**ORIGIN, "Idempotency-Key": str(uuid.uuid4())}, json={
        "brand_id": B1, "name": "m39 other account", "template_id": "whatsapp_educational",
        "settings": {"account_ids": [a2], "topic_rotation": ["One topic", "Two topic"]}})
    _err(r, 403, "ACCOUNT_SCOPE_DENIED")
    r = c.post("/sandbox/v1/automations", headers={**ORIGIN, "Idempotency-Key": str(uuid.uuid4())}, json={
        "brand_id": B2, "name": "m39 other brand", "template_id": "whatsapp_educational",
        "settings": {"account_ids": [b1], "topic_rotation": ["One topic", "Two topic"]}})
    assert r.status_code == 403
    ok = _ok(c.post("/sandbox/v1/automations", headers={**ORIGIN, "Idempotency-Key": str(uuid.uuid4())}, json={
        "brand_id": B1, "name": "m39 own account", "template_id": "whatsapp_educational",
        "settings": {"account_ids": [a1], "topic_rotation": ["One topic", "Two topic"]}}), 201)
    _err(c.post(f"/sandbox/v1/automations/{ok['automation_id']}/schedules", headers=ORIGIN, json={
        "kind": "daily", "spec": {"times": ["06:15"]}, "timezone": "UTC", "account_id": a2}), 403,
        "ACCOUNT_SCOPE_DENIED")
    # brand-scoped member: the other brand's takeover fence, policies and automations are out of scope
    assert c.get(f"/sandbox/v1/automations/takeovers/{B2}").status_code == 403
    assert c.get(f"/sandbox/v1/clients/{CID}/brands/{B2}/policies").status_code == 403
    # a brand-scoped principal's own brand overrides the requested one: asking for B2 lists only B1 rows
    lst = _ok(c.get("/sandbox/v1/automations", params={"brand_id": B2}))
    assert lst["items"] and all(i["brand_id"] == B1 for i in lst["items"])


# ---- suspended client (last: it suspends the module's client) ---------------------------------------------------
def test_suspending_the_client_revokes_every_session_and_refuses_login(app, world):
    inv = invite(app, "susp")
    c, r = accept(app, "susp", inv["token"])
    _ok(r)
    assert c.get("/sandbox/v1/approvals").status_code == 200
    pc = client(app)
    cur = _ok(pc.get(f"/sandbox/v1/clients/{CID}", headers=BH("padmin"), params={"tenant_id": CID}))
    out = _ok(pc.post(f"/sandbox/v1/platform/clients/{CID}/status", headers=BH("padmin"),
                      json={"status": "suspended", "reason": "synthetic suspension", "expected_version": cur["version"]}))
    assert out["reconciliation"]["revoked_sessions"] >= 1
    assert c.get("/sandbox/v1/approvals").status_code == 401
    _, r = login(app, "susp")
    assert r.status_code == 403 and r.json()["reason"] == "CLIENT_SUSPENDED"
    r = pc.post(f"/sandbox/v1/clients/{CID}/invitations", headers=BH("admin"), json={
        "actor_id": f"{CID}-late", "display_name": "late", "roles": ["publisher"], "email": "late@m39.test"})
    _err(r, 403, "CLIENT_SUSPENDED")
