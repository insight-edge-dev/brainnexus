"""Mission 39 lane H: independent approval enforcement and its adversarial matrix (sandbox, pre-T00; DB of
``./dev.sh test backend``). Every identity, approval and sign-off here is SYNTHETIC test data (never a real human
approval); nothing is published or sent anywhere (mock delivery only).

The single decision function is ``core.approval_decision``: ``decide`` (the only GO/REJECTED writer, behind
``POST /sandbox/v1/approvals/{id}/decision``) and ``publish_authorization`` (publish gate + W14 scheduling facts).
"""

from __future__ import annotations

import secrets
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain.pipeline import _approval_facts
from brain_nexus.core import approval_decision as AD
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Decision, PublishRequest, Route, Scope
from brain_nexus.publishing.gate import PublishGate
from brain_nexus.scenarios import inprocess
from brain_nexus.workflows.automation.store import AutomationStore

UTC = timezone.utc
OP = "platform-operator"
A, F, X = "m39a", "m39f", "m39x"  # dual-policy client, regulated client, another client
DUAL, SINGLE, FB = f"{A}-dual", f"{A}-single", f"{F}-one"
PROP = {DUAL: f"{DUAL}-p", SINGLE: f"{SINGLE}-p", FB: f"{FB}-p"}
TOK: dict[str, str] = {"padmin": secrets.token_urlsafe(32)}
TABLE: dict[str, dict] = {TOK["padmin"]: {"actor_id": "m39-padmin", "roles": ["platform_admin"], "tenant_id": OP,
                                          "human": True}}
SPECS = {
    f"{A}:admin": {"tenant_id": A, "roles": ["tenant_admin"], "human": True},
    f"{A}:author": {"tenant_id": A, "roles": ["brand_editor", "publisher", "sandbox_approver"], "human": True,
                    "brand_id": DUAL},
    f"{A}:appr1": {"tenant_id": A, "roles": ["sandbox_approver"], "human": True, "brand_id": DUAL},
    f"{A}:appr1-alt": {"tenant_id": A, "roles": ["sandbox_approver", "viewer"], "human": True},  # same IdP user
    f"{A}:appr2": {"tenant_id": A, "roles": ["sandbox_approver"], "human": True, "brand_id": DUAL},
    f"{A}:appr3": {"tenant_id": A, "roles": ["sandbox_approver"], "human": True, "brand_id": DUAL},
    f"{A}:nonhuman": {"tenant_id": A, "roles": ["sandbox_approver"], "human": False, "brand_id": DUAL},
    f"{A}:runner": {"tenant_id": A, "roles": ["automation_runner", "sandbox_approver"], "human": False,
                    "brand_id": DUAL},
    f"{A}:runner-human": {"tenant_id": A, "roles": ["sandbox_approver"], "human": True, "brand_id": DUAL,
                          "actor_id": f"automation-runner:{DUAL}"},
    f"{A}:single-appr": {"tenant_id": A, "roles": ["sandbox_approver"], "human": False, "brand_id": SINGLE},
    f"{F}:admin": {"tenant_id": F, "roles": ["tenant_admin"], "human": True},
    f"{F}:appr": {"tenant_id": F, "roles": ["sandbox_approver"], "human": True, "brand_id": FB},
    f"{F}:fin": {"tenant_id": F, "roles": ["financial_reviewer"], "human": True, "brand_id": FB},
    f"{F}:fin-nonhuman": {"tenant_id": F, "roles": ["financial_reviewer"], "human": False, "brand_id": FB},
    f"{X}:appr": {"tenant_id": X, "roles": ["sandbox_approver"], "human": True, "brand_id": f"{X}-one"},
}
for _k, _spec in SPECS.items():
    _t = secrets.token_urlsafe(32)
    TOK[_k] = _t
    TABLE[_t] = {"actor_id": _spec.pop("actor_id", _k.replace(":", "-")), **_spec}
HASH = "ab" * 32


def H(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[key]}", "Idempotency-Key": f"m39-{uuid.uuid4()}"}


def _ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:600]}"
    return r.json()


def _err(r, status, code):
    assert r.status_code == status and r.json()["error_code"] == code, f"{r.status_code} {r.text[:600]}"


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m39-runs")))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    with inprocess.build_client(settings, db, TABLE) as client:
        yield client
    mp.undo()


@pytest.fixture(scope="module")
def world(c, admin_engine):
    for cid, brands, settings in ((A, [DUAL, SINGLE], {}), (F, [FB], {"regulated": True}), (X, [f"{X}-one"], {})):
        cr = _ok(c.post("/sandbox/v1/platform/clients", headers=H("padmin"), json={
            "tenant_id": cid, "display_name": f"M39 approvals {cid} (synthetic)", "settings": settings,
            "brands": [{"brand_id": b, "name": b} for b in brands]}), 201)
        _ok(c.post(f"/sandbox/v1/platform/clients/{cid}/status", headers=H("padmin"),
                   json={"status": "active", "reason": "onboarded", "expected_version": cr["version"]}))
    b = _ok(c.get(f"/sandbox/v1/clients/{A}/brands/{DUAL}", headers=H(f"{A}:admin")))
    _ok(c.patch(f"/sandbox/v1/clients/{A}/brands/{DUAL}", headers=H(f"{A}:admin"),
                json={"expected_version": b["version"], "settings": {"approval_policy": "dual_independent"}}))
    pol = _ok(c.get(f"/sandbox/v1/clients/{A}/brands/{DUAL}/policies", headers=H(f"{A}:admin")))
    assert pol["approval_policy"] == "dual_independent" and pol["enforcement"]["approval_policy"] == "ENFORCED"
    with admin_engine.begin() as conn:
        for brand, prop in PROP.items():
            tid = A if brand.startswith(A) else F
            conn.execute(text("INSERT INTO properties (property_id, tenant_id, brand_id, slug, risk_class) VALUES"
                              " (:p, :t, :b, :s, 'STANDARD')"), {"p": prop, "t": tid, "b": brand, "s": prop})
        # one IdP user behind two actor ids (two memberships) of client A: one human, two "identities"
        uid = conn.execute(text("INSERT INTO users (issuer, subject) VALUES ('https://idp.m39.test', :s)"
                                " RETURNING user_id"), {"s": f"m39-appr1-{uuid.uuid4().hex[:6]}"}).scalar_one()
        for actor, brand in ((f"{A}-appr1", DUAL), (f"{A}-appr1-alt", None)):
            conn.execute(text("INSERT INTO tenant_memberships (user_id, tenant_id, brand_id, actor_id, roles, kind,"
                              " created_by) VALUES (:u, :t, :b, :a, ARRAY['sandbox_approver'], 'internal', 'm39')"),
                         {"u": uid, "t": A, "b": brand, "a": actor})
    return {"user": str(uid)}


def _approval(admin_engine, tid=A, brand=DUAL, *, author=f"{A}-author", risk="standard", level="L1",
              expires: datetime | None = None, h: str = HASH) -> str:
    aid = uuid.uuid4()
    with admin_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256, author_id,"
            " risk_class, level, decision, source, synthetic, expires_at) VALUES (:a, :t, :b, :p, :s, :h, :au, :r, :l,"
            " 'PENDING', 'sandbox', true, :x)"),
            {"a": aid, "t": tid, "b": brand, "p": PROP.get(brand), "s": f"m39:{aid}", "h": h, "au": author, "r": risk,
             "l": level, "x": expires})
    return str(aid)


def _decide(c, aid, key, decision="approve", h=HASH, **extra):
    return c.post(f"/sandbox/v1/approvals/{aid}/decision", headers=H(key),
                  json={"decision": decision, "asset_hash": h, "note": "synthetic independent review", **extra})


def _row(admin_engine, aid):
    with admin_engine.begin() as conn:
        return dict(conn.execute(text("SELECT * FROM approvals WHERE approval_id=:a"), {"a": uuid.UUID(aid)})
                    .mappings().one())


def _refusals(admin_engine, aid, code):
    with admin_engine.begin() as conn:
        return conn.execute(text("SELECT count(*) FROM audit_log WHERE event->'envelope'->>'event_type'="
                                 "'approval.decision_refused' AND event->'detail'->>'approval_id'=:a AND"
                                 " event->'detail'->>'error_code'=:c"), {"a": aid, "c": code}).scalar()


# ---- dual_independent ------------------------------------------------------------------------------------------
def test_dual_independent_needs_two_distinct_humans(c, world, admin_engine):
    aid = _approval(admin_engine)
    first = _ok(_decide(c, aid, f"{A}:appr1"))
    assert first["decision"] == "PENDING" and first["receipt"] is None
    assert first["signoffs"]["policy"] == "dual_independent" and first["signoffs"]["collected"] == 1
    assert first["signoffs"]["satisfied"] is False and _row(admin_engine, aid)["decision"] == "PENDING"
    listed = next(i for i in _ok(c.get("/sandbox/v1/approvals", headers=H(f"{A}:appr2")))["items"]
                  if i["approval_id"] == aid)
    assert listed["decision"] == "PENDING" and listed["content_version"] == 1
    for who, why in (("appr2", None), ("appr1", "SIGNED"), ("appr1-alt", "SIGNED"), ("author", "OWN_WORK")):  # the list says so before they try
        seen = _ok(c.get("/sandbox/v1/approvals", headers=H(f"{A}:{who}")))["items"]
        assert next(i for i in seen if i["approval_id"] == aid)["why_not"] == why
    # adversarial: same human twice (same session/actor), same human via another actor id / role set
    _err(_decide(c, aid, f"{A}:appr1"), 409, "DUPLICATE_APPROVER")
    _err(_decide(c, aid, f"{A}:appr1-alt"), 409, "DUPLICATE_APPROVER")
    # adversarial: the author (who also holds sandbox_approver) can never sign
    _err(_decide(c, aid, f"{A}:author"), 409, "SELF_APPROVAL")
    # adversarial: a non-human principal and a workload/runner identity can never be the second signer
    _err(_decide(c, aid, f"{A}:nonhuman"), 403, "HUMAN_APPROVER_REQUIRED")
    _err(_decide(c, aid, f"{A}:runner"), 403, "WORKLOAD_IDENTITY_REFUSED")
    _err(_decide(c, aid, f"{A}:runner-human"), 403, "WORKLOAD_IDENTITY_REFUSED")
    assert _row(admin_engine, aid)["decision"] == "PENDING"
    assert _refusals(admin_engine, aid, "DUPLICATE_APPROVER") == 2 and _refusals(admin_engine, aid, "SELF_APPROVAL") == 1
    second = _ok(_decide(c, aid, f"{A}:appr2"))
    assert second["decision"] == "GO" and second["receipt"]["synthetic"] is True
    assert second["signoffs"]["collected"] == 2 and second["signoffs"]["satisfied"] is True
    _err(_decide(c, aid, f"{A}:appr3"), 409, "ALREADY_DECIDED")
    view = _ok(c.get(f"/sandbox/v1/approvals/{aid}/signoffs", headers=H(f"{A}:appr3")))
    assert [h["approver_id"] for h in view["history"]] == [f"{A}-appr1", f"{A}-appr2"]
    assert view["publish_authorization"] == {"authorized": True, "reason": None}


def test_single_policy_keeps_one_independent_approver(c, world, admin_engine):
    aid = _approval(admin_engine, brand=SINGLE)
    out = _ok(_decide(c, aid, f"{A}:single-appr"))  # Mission 38 behaviour: one sandbox approver (synthetic GO)
    assert out["decision"] == "GO" and out["signoffs"]["policy"] == "single_independent"


def test_reject_by_one_eligible_reviewer_is_final(c, world, admin_engine):
    aid = _approval(admin_engine)
    assert _ok(_decide(c, aid, f"{A}:appr1", "reject"))["decision"] == "REJECTED"
    _err(_decide(c, aid, f"{A}:appr2"), 409, "ALREADY_DECIDED")


def test_cross_tenant_approval_is_invisible(c, world, admin_engine):
    aid = _approval(admin_engine)
    _err(_decide(c, aid, f"{X}:appr"), 404, "NOT_FOUND")
    r = c.get(f"/sandbox/v1/approvals/{aid}/signoffs", headers=H(f"{X}:appr"))
    assert r.status_code == 404
    assert _row(admin_engine, aid)["decision"] == "PENDING"


# ---- expiry ----------------------------------------------------------------------------------------------------
def test_expired_approval_cannot_be_decided(c, world, admin_engine):
    aid = _approval(admin_engine, expires=datetime.now(UTC) - timedelta(minutes=1))
    _err(_decide(c, aid, f"{A}:appr1"), 409, "APPROVAL_EXPIRED")
    assert _refusals(admin_engine, aid, "APPROVAL_EXPIRED") == 1


def test_an_expired_first_signoff_no_longer_counts(c, world, admin_engine):
    aid = _approval(admin_engine)
    with admin_engine.begin() as conn:  # a sign-off by appr1 that expired (older than the sign-off TTL)
        conn.execute(text(
            "INSERT INTO approval_signoffs (signoff_id, tenant_id, brand_id, approval_id, approver_actor_id, human_key,"
            " approver_human, roles, capacity, decision, asset_sha256, content_version, policy, created_at, expires_at)"
            " VALUES (:s, :t, :b, :a, :ap, :hk, true, ARRAY['sandbox_approver'], 'content', 'approve', :h, 1,"
            " 'dual_independent', now() - interval '4 days', now() - interval '1 day')"),
            {"s": uuid.uuid4(), "t": A, "b": DUAL, "a": uuid.UUID(aid), "ap": f"{A}-appr1",
             "hk": f"user:{world['user']}", "h": HASH})
    assert _ok(_decide(c, aid, f"{A}:appr2"))["decision"] == "PENDING"  # the expired one does not count
    assert _ok(_decide(c, aid, f"{A}:appr1"))["decision"] == "GO"  # appr1 may sign again (its old one expired)


# ---- content change ----------------------------------------------------------------------------------------------
def _revise(c, aid, key, new_hash, expected):
    return c.post(f"/sandbox/v1/approvals/{aid}/revision", headers=H(key),
                  json={"asset_hash": new_hash, "expected_content_version": expected, "reason": "copy edit"})


def test_content_change_voids_signoffs_and_requires_new_approval(c, world, admin_engine):
    aid = _approval(admin_engine)
    assert _ok(_decide(c, aid, f"{A}:appr1"))["decision"] == "PENDING"
    new = "cd" * 32
    _err(_revise(c, aid, f"{A}:appr2", new, 1), 403, "FORBIDDEN")  # an approver cannot rewrite content
    rev = _ok(_revise(c, aid, f"{A}:author", new, 1))
    assert rev["content_version"] == 2 and rev["voided_signoffs"] == 1 and rev["decision"] == "PENDING"
    _err(_revise(c, aid, f"{A}:author", "ef" * 32, 1), 409, "VERSION_CONFLICT")
    # approving after the content change: the old hash and the old version are refused
    _err(_decide(c, aid, f"{A}:appr2"), 409, "ASSET_HASH_MISMATCH")
    _err(_decide(c, aid, f"{A}:appr2", h=new, content_version=1), 409, "CONTENT_CHANGED")
    # appr1's sign-off was on version 1: it no longer counts, so appr2 alone is not enough
    assert _ok(_decide(c, aid, f"{A}:appr2", h=new, content_version=2))["decision"] == "PENDING"
    assert _ok(_decide(c, aid, f"{A}:appr1", h=new))["decision"] == "GO"
    # a change AFTER GO sends it back to PENDING and removes the publish authorization
    rev2 = _ok(_revise(c, aid, f"{A}:author", "ef" * 32, 2))
    assert rev2["previous_decision"] == "GO" and rev2["decision"] == "PENDING"
    row = _row(admin_engine, aid)
    assert row["decision"] == "PENDING" and row["approver_id"] is None and row["content_version"] == 3
    assert row["invalidated_reason"].startswith("CONTENT_CHANGED")
    view = _ok(c.get(f"/sandbox/v1/approvals/{aid}/signoffs", headers=H(f"{A}:appr3")))
    assert view["publish_authorization"]["authorized"] is False and view["requirement"]["collected"] == 0


def test_signoffs_are_append_only(admin_engine, c, world):
    aid = _approval(admin_engine)
    _ok(_decide(c, aid, f"{A}:appr1"))
    with pytest.raises(Exception):
        with admin_engine.begin() as conn:
            conn.execute(text("UPDATE approval_signoffs SET decision='reject' WHERE approval_id=:a"),
                         {"a": uuid.UUID(aid)})
    with pytest.raises(Exception):  # the DB itself refuses a second live sign-off by the same human
        with admin_engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO approval_signoffs (signoff_id, tenant_id, approval_id, approver_actor_id, human_key,"
                " approver_human, roles, capacity, decision, asset_sha256, content_version, policy, expires_at)"
                " SELECT gen_random_uuid(), tenant_id, approval_id, approver_actor_id, human_key, approver_human,"
                " roles, capacity, decision, asset_sha256, content_version, policy, expires_at FROM approval_signoffs"
                " WHERE approval_id=:a"), {"a": uuid.UUID(aid)})


# ---- financial reviewer ---------------------------------------------------------------------------------------
def test_regulated_client_needs_a_financial_reviewer(c, world, admin_engine):
    aid = _approval(admin_engine, tid=F, brand=FB, author=f"{F}-author", risk="regulated", level="L4_qualified_human")
    out = _ok(_decide(c, aid, f"{F}:appr"))
    assert out["decision"] == "PENDING" and out["signoffs"]["financial_review_required"] is True
    assert "a financial_reviewer sign-off" in out["signoffs"]["missing"]
    _err(_decide(c, aid, f"{F}:fin-nonhuman"), 403, "HUMAN_APPROVER_REQUIRED")
    fin = _ok(_decide(c, aid, f"{F}:fin"))
    assert fin["decision"] == "GO" and fin["capacity"] == "financial"
    # standard content of the same client keeps the single approver
    std = _approval(admin_engine, tid=F, brand=FB, author=f"{F}-author")
    assert _ok(_decide(c, std, f"{F}:appr"))["decision"] == "GO"


# ---- publish gate, scheduling facts, scheduled fires, background bypass ----------------------------------------
def _req(aid: str | None, brand=DUAL, tid=A, h=HASH) -> PublishRequest:
    return PublishRequest(route=Route(scope=Scope(tenant_id=tid, brand_id=brand, property_id=PROP[brand]),
                                      platform="youtube", account_id="acct-1", format="post"),
                          asset_sha256=h, idempotency_key=f"m39-pub-{uuid.uuid4()}", config_generation=1,
                          mode="sandbox", author_id=f"{A}-author", approval_id=aid)


def _runner(brand=DUAL, tid=A) -> Principal:
    from brain_nexus.workflows.automation.runner_identity import runner_principal

    rp = runner_principal(tid, brand, "sched-m39")
    return Principal(actor_id=rp.actor_id, roles=rp.roles,
                     scope=Scope(tenant_id=tid, brand_id=brand, property_id=PROP[brand]), human=False)


def _platform_in_scope(settings) -> bool:
    return "youtube" in settings.platforms.in_planning_scope


def test_runner_cannot_publish_without_complete_independent_approval(c, world, admin_engine, db, settings):
    if not _platform_in_scope(settings):
        pytest.skip("youtube not in the planning scope of this configuration")
    gate = PublishGate(db, settings)
    out = gate.publish(_runner(), _req(None))
    assert out.decision is Decision.HOLD and out.reason == "APPROVAL_REQUIRED"
    aid = _approval(admin_engine)
    _ok(_decide(c, aid, f"{A}:appr1"))
    out = gate.publish(_runner(), _req(aid))
    assert out.decision is Decision.HOLD and out.reason == "APPROVAL_NOT_GO"
    # a background worker that wrote GO directly (bypassing the decision function) still cannot publish
    with admin_engine.begin() as conn:
        conn.execute(text("UPDATE approvals SET decision='GO', approver_id=:x WHERE approval_id=:a"),
                     {"x": f"{A}-appr1", "a": uuid.UUID(aid)})
    out = gate.publish(_runner(), _req(aid))
    assert out.decision is Decision.HOLD and out.reason == "INDEPENDENT_APPROVAL_INCOMPLETE"
    facts = _approval_facts(c.app.state.sandbox.brain, A, DUAL, aid)
    assert facts["decision"] == "HELD:INDEPENDENT_APPROVAL_INCOMPLETE"  # the W14 preflight blocks it as non-GO
    # the properly approved one is authorized (mock delivery only: synthetic receipt, nothing external)
    ok_id = _approval(admin_engine)
    _ok(_decide(c, ok_id, f"{A}:appr1"))
    _ok(_decide(c, ok_id, f"{A}:appr2"))
    out = gate.publish(_runner(), _req(ok_id))
    assert out.decision is Decision.ALLOW and out.receipt["synthetic"] is True
    out = gate.publish(_runner(), _req(ok_id, h="ef" * 32))
    assert out.decision is Decision.HOLD and out.reason == "ASSET_HASH_MISMATCH"
    assert _approval_facts(c.app.state.sandbox.brain, A, DUAL, ok_id)["decision"] == "GO"


def test_the_approval_of_one_video_address_opens_no_other_video(c, world, admin_engine, db, settings):
    """Mission 45: at the gate an approved address is exactly the page a person looked at, also for a property with its own list."""
    if not _platform_in_scope(settings):
        pytest.skip("youtube not in the planning scope of this configuration")
    seen, other, prop, acct = "dQw4w9WgXcQ", "aaaaaaaaaaa", PROP[DUAL], f"{A}-page-acct"
    watch = "https://www.youtube.com/watch?v="
    aid = _approval(admin_engine)
    _ok(_decide(c, aid, f"{A}:appr1"))
    _ok(_decide(c, aid, f"{A}:appr2"))

    def out(*links):
        r = _req(aid)
        return PublishGate(db, settings).publish(_runner(), r.model_copy(update={"destinations": links, "route": r.route.model_copy(update={"account_id": acct})}))

    q = {"t": A, "b": DUAL, "p": prop, "a": acct}
    with admin_engine.begin() as x:
        x.execute(text("INSERT INTO social_accounts (account_id, tenant_id, brand_id, property_id, platform, handle, display_name, status, approval_required, created_by)"
                       " VALUES (:a, :t, :b, :p, 'youtube', :a, 'Made up', 'draft', true, 'test')"), q)
        x.execute(text("INSERT INTO property_routes (tenant_id, brand_id, property_id, platform, account_id, format, action, mode, evidence_state, evidence_ref, evidence_by,"
                       " evidence_at, created_by, updated_by) VALUES (:t, :b, :p, 'youtube', :a, 'post', 'publish', 'automatic', 'verified', 'made up', 'two', now(), 'one', 'one')"), q)
        x.execute(text("INSERT INTO property_destinations (tenant_id, brand_id, property_id, url, label, purpose, state, proposed_by, decided_by, decided_at)"
                       " VALUES (:t, :b, :p, :u, 'A video', 'other', 'approved', 'one', 'two', now())"), {**q, "u": watch + seen})

    def made_before(yes: bool) -> None:
        with admin_engine.begin() as x:
            x.execute(text("SET LOCAL session_replication_role = replica"))  # nobody can change this in the application
            x.execute(text("UPDATE properties SET carried_over = :c WHERE property_id = :p"), {"c": yes, "p": prop})

    try:
        for before in (False, True):  # the list of the property itself, and the pages of the brand for a property of before
            made_before(before)
            for link in (watch + other, "https://www.youtube.com/watch", f"https://youtu.be/{other}", f"{watch}{seen}&list=PL1", f"{watch}{seen}/more"):
                r = out(watch + seen, link)
                assert (r.decision, r.reason) == (Decision.DENY, "DESTINATION_NOT_REGISTERED"), link
            for link in (watch + seen, f"{watch}{seen}&utm_source=youtube&utm_content=piece-1", f"https://youtu.be/{seen}?si=abc", f"https://YouTube.com/shorts/{seen}"):
                r = out(link)  # the address is no reason any more: the gate goes on to the limits of the account, which this one does not have
                assert (r.decision, r.reason) == (Decision.HOLD, "LIMITS_UNKNOWN"), link
    finally:
        made_before(True)


def test_scheduled_fire_cannot_reach_publication_without_the_second_approver(c, world, admin_engine, db, settings):
    acc = _ok(c.post("/sandbox/v1/accounts", headers=H(f"{A}:admin"), json={
        "brand_id": DUAL, "platform": "whatsapp", "handle": f"{A}-wa", "display_name": "m39 wa", "timezone": "UTC",
        "approved_formats": ["whatsapp_text"], "credential_ref": f"vault://bn/{A}/wa"}), 201)
    a = _ok(c.post("/sandbox/v1/automations", headers=H(f"{A}:author"), json={
        "brand_id": DUAL, "name": "M39 dual", "template_id": "whatsapp_educational",
        "settings": {"account_ids": [acc["account_id"]], "topic_rotation": ["One topic", "Two topic"]}}), 201)
    aid = a["automation_id"]
    assert _ok(c.post(f"/sandbox/v1/automations/{aid}/versions/1/validate", headers=H(f"{A}:author")))["valid"]
    ap = _ok(c.post(f"/sandbox/v1/automations/{aid}/versions/1/approve", headers=H(f"{A}:appr1"),
                    json={"note": "synthetic independent review"}))
    _ok(c.post(f"/sandbox/v1/automations/{aid}/status", headers=H(f"{A}:author"),
               json={"status": "active", "expected_version": ap["version"]}))
    s = _ok(c.post(f"/sandbox/v1/automations/{aid}/schedules", headers=H(f"{A}:author"), json={
        "kind": "daily", "spec": {"times": ["06:15"]}, "timezone": "UTC", "account_id": acc["account_id"]}), 201)
    approval = _approval(admin_engine, author="agent:A15")
    seen: list[Principal] = []

    @contextmanager
    def factory(p):  # what the scheduler activity passes: an executor inside the runner workload session
        seen.append(p)
        yield lambda pp, plan, run_row: {"run_id": str(uuid.uuid4()), "run_status": "AWAITING_APPROVAL",
                                          "waiting_for": {"stage": "approval", "approval_id": approval},
                                          "published": False}

    slot = datetime.fromisoformat(s["next_run_at"].replace("Z", "+00:00"))
    st = AutomationStore(c.app.state.sandbox.db, c.app.state.sandbox.settings)
    out = st.fire(A, s["schedule_id"], slot, executor_factory=factory, now=slot + timedelta(minutes=1))
    assert out["run_id"] and out["run_status"] == "awaiting_approval", out
    assert seen and seen[0].actor_id == f"automation-runner:{DUAL}" and not seen[0].human
    # the runner cannot approve its own run's content, and one human approver is not enough
    _err(_decide(c, approval, f"{A}:runner"), 403, "WORKLOAD_IDENTITY_REFUSED")
    assert _ok(_decide(c, approval, f"{A}:appr1"))["decision"] == "PENDING"
    with db.scoped(A, DUAL) as conn:
        row = AD.load(conn, approval)
        assert AD.publish_authorization(conn, row, HASH) == "APPROVAL_NOT_GO"
    if _platform_in_scope(settings):
        out = PublishGate(db, settings).publish(_runner(), _req(approval))
        assert out.decision is Decision.HOLD and out.reason == "APPROVAL_NOT_GO"
    assert _ok(_decide(c, approval, f"{A}:appr2"))["decision"] == "GO"
    with db.scoped(A, DUAL) as conn:
        assert AD.publish_authorization(conn, AD.load(conn, approval), HASH) is None
