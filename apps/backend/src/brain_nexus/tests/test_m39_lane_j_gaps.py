"""Mission 39 lane J: RC4 gap closure over the sandbox API and stores (DB-backed; mock Google transport, synthetic
receipts only, no network, no provider call).

* publication start: human publisher/tenant_admin only, Idempotency-Key, destination + capability checks, HELD
  without an independent approval (no workflow started), PublicationWorkflow on Temporal through the sole gate,
  duplicate requests never upload twice;
* account scope: a member scoped to account A cannot act on account B (publishing, YouTube, WhatsApp);
* platform administrator: explicit, audited cross-tenant reads + authority-removing actions only;
* invitations: Idempotency-Key replay never re-reveals the token; client-wide accept/start limit;
* sign-offs: session handle recorded, ms-Z timestamps;
* cascade-paused schedules resume when the cause clears (never human-paused ones).
"""

from __future__ import annotations

import os
import re
import secrets
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator, Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.publishing.engine.factory import build_services
from brain_nexus.publishing.youtube.config import CHUNK_QUANTUM, load_youtube_config
from brain_nexus.publishing.youtube.mock_transport import MockGoogleTransport
from brain_nexus.tests import test_m39_yt_api as YT
from brain_nexus.tests.conftest import T1, T2

B, P_STD = YT.B, YT.P_STD
OP = os.environ.get("BN_PLATFORM_OPERATOR_TENANT", "platform-operator")
SCOPED, PADMIN, NOTADMIN, APPROVER = (secrets.token_urlsafe(32) for _ in range(4))
ACC_A, ACC_B = "m39j-acct-a", "m39j-acct-b"
WA_A, WA_B = "m39j-wa-a", "m39j-wa-b"
TABLE = {
    **YT.TABLE,
    SCOPED: {"actor_id": "m39j-scoped", "roles": ["publisher", "tenant_admin"], "tenant_id": T1, "brand_id": B,
             "human": True, "accounts": [ACC_A, WA_A]},
    PADMIN: {"actor_id": "m39j-padmin", "roles": ["platform_admin"], "tenant_id": OP, "human": True},
    NOTADMIN: {"actor_id": "m39j-t2", "roles": ["publisher", "tenant_admin"], "tenant_id": T2, "human": True},
    APPROVER: {"actor_id": "m39j-approver", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B,
               "human": True},
}
H = {"Authorization": f"Bearer {YT.PUB}"}
H_ED, H_BOT = {"Authorization": f"Bearer {YT.ED}"}, {"Authorization": f"Bearer {YT.BOT}"}
H_SC, H_PA = {"Authorization": f"Bearer {SCOPED}"}, {"Authorization": f"Bearer {PADMIN}"}
H_NA, H_AP = {"Authorization": f"Bearer {NOTADMIN}"}, {"Authorization": f"Bearer {APPROVER}"}
MS_Z = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")


@pytest.fixture(scope="module")
def env(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand M39 YT (tests)') ON CONFLICT DO NOTHING"),
                  {"b": B, "t": T1})
        c.execute(text("INSERT INTO properties VALUES (:p, :t, :b, 'm39yt-standard', 'STANDARD') ON CONFLICT DO NOTHING"),
                  {"p": P_STD, "t": T1, "b": B})
        c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:o, 'Platform operator') ON CONFLICT DO NOTHING"),
                  {"o": OP})
    mock = MockGoogleTransport()
    assets = YT.DictAssets()
    app = create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE))
    services = build_services(db, settings, config=load_youtube_config(YT.CFG.get), transport=mock, assets=assets)
    app.state.publishing_services = services
    for a in (ACC_A, ACC_B):
        YT._account(admin_engine, a)
    for a in (WA_A, WA_B):
        YT._account(admin_engine, a, platform="whatsapp")
    return {"client": TestClient(app), "mock": mock, "assets": assets, "services": services, "app": app}


def _start(c, job_id, headers=H, key=None):
    return c.post(f"/sandbox/v1/publishing/jobs/{job_id}/start",
                  headers={**headers, "Idempotency-Key": key or f"start-{uuid.uuid4()}"})


def _go_approval(admin_engine, asset: str) -> str:
    """Synthetic fixture GO by a human distinct from the author and the caller (labelled synthetic, never evidence)."""
    aid = uuid.uuid4()
    with admin_engine.begin() as a:
        a.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256,"
            " author_id, approver_id, approver_role, approver_human, risk_class, level, decision, source,"
            " synthetic, expires_at) VALUES (:i, :t, :b, :p, 'asset', :h, 'author-x', 'human-approver-2',"
            " 'brand_approver', true, 'standard', 'L2_human', 'GO', 'SYNTHETIC', true, now() + interval '1 hour')"),
            {"i": aid, "t": T1, "b": B, "p": P_STD, "h": asset})
    return str(aid)


# ---- 1. publication job start ----------------------------------------------------------------------------------
def test_start_is_held_without_an_independent_approval_and_starts_nothing(env, admin_engine):
    c, mock = env["client"], env["mock"]
    acct = YT._account(admin_engine, "m39j-held")
    assert YT._connect(c, mock, acct)[1].status_code == 200
    job = YT._submit(c, acct, sha=env["assets"].add(os.urandom(CHUNK_QUANTUM + 5))).json()
    before = mock.inserted
    r = _start(c, job["job_id"])
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "HELD" and out["reason"] == "APPROVAL_REQUIRED" and out["workflow_id"] is None
    assert out["job"]["state"] == "HELD" and out["synthetic"] is True and out["live_publishing_enabled"] is False
    assert mock.inserted == before
    # an approval that does not cover this asset hash is not an authorization either
    other = _go_approval(admin_engine, "0" * 64)
    job2 = YT._submit(c, acct, sha=env["assets"].add(os.urandom(CHUNK_QUANTUM + 6)), approval_id=other).json()
    assert _start(c, job2["job_id"]).json()["reason"] == "ASSET_HASH_MISMATCH"
    assert mock.inserted == before


def test_start_roles_key_and_disabled_platform(env, admin_engine):
    c = env["client"]
    acct = YT._account(admin_engine, "m39j-roles")
    job = YT._submit(c, acct, sha=env["assets"].add(os.urandom(CHUNK_QUANTUM + 7))).json()
    no_key = c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/start", headers=H)
    assert no_key.status_code == 400 and no_key.json()["error_code"] == "IDEMPOTENCY_KEY_REQUIRED"
    assert _start(c, job["job_id"], H_BOT).json()["error_code"] == "HUMAN_REQUIRED"  # workload refused
    assert _start(c, job["job_id"], H_ED).json()["error_code"] == "FORBIDDEN"  # brand_editor cannot start
    assert _start(c, job["job_id"], {"Authorization": f"Bearer {YT.CLIENT}"}).status_code == 403
    assert _start(c, job["job_id"], {"Authorization": f"Bearer {YT.OTHER}"}).status_code == 404  # other brand
    assert _start(c, str(uuid.uuid4())).status_code == 404


def test_start_runs_the_workflow_through_the_gate_and_never_publishes_twice(env, admin_engine):
    c, mock = env["client"], env["mock"]
    acct = YT._account(admin_engine, "m39j-pub")
    assert YT._connect(c, mock, acct)[1].status_code == 200
    sha = env["assets"].add(os.urandom(CHUNK_QUANTUM * 2 + 11))
    job = YT._submit(c, acct, sha=sha, approval_id=_go_approval(admin_engine, sha)).json()
    before = mock.inserted
    key = f"start-{uuid.uuid4()}"
    r = _start(c, job["job_id"], key=key)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "COMPLETED" and out["dispatch"] == "inprocess" and out["workflow_id"]
    assert out["outcome"]["state"] == "PUBLISHED" and out["job"]["state"] == "PUBLISHED"
    assert out["job"]["receipt"]["synthetic"] is True and mock.inserted == before + 1
    again = _start(c, job["job_id"], key=key)  # same key: the stored response, nothing runs
    assert again.status_code == 200 and again.json() == out
    other_key = _start(c, job["job_id"])  # a new key: the job is already published -> no second workflow
    assert other_key.json()["status"] == "ALREADY_PUBLISHED" and other_key.json()["workflow_id"] is None
    assert c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute", headers=H).json()["state"] == "PUBLISHED"
    assert mock.inserted == before + 1  # exactly one upload whatever the duplicates
    dup = YT._submit(c, acct, sha=sha)  # same billable work, new job: refused before any start
    assert dup.status_code == 409 and dup.json()["error_code"] == "DUPLICATE_PUBLICATION"
    with admin_engine.connect() as a:
        rows = a.execute(text("SELECT decision, synthetic, mode FROM publish_records WHERE idempotency_key LIKE :k"),
                         {"k": f"pub:{job['job_id']}:%"}).all()
    assert rows == [("ALLOW", True, "sandbox")]
    hist = [e["event"] for e in c.get(f"/sandbox/v1/publishing/jobs/{job['job_id']}/history", headers=H
                                      ).json()["items"]]
    assert hist.count("published") == 1 and hist.count("attempt_started") == 1
    j3 = YT._submit(c, acct, sha=env["assets"].add(os.urandom(CHUNK_QUANTUM + 9))).json()
    conflict = _start(c, j3["job_id"], key=key)  # same key, other job -> conflict, never another start
    assert conflict.status_code == 409 and conflict.json()["error_code"] == "IDEMPOTENCY_CONFLICT"


# ---- 2. account scope -----------------------------------------------------------------------------------------
def test_account_scoped_member_cannot_act_on_another_account(env, admin_engine):
    c, mock = env["client"], env["mock"]
    for a in (ACC_A, ACC_B):
        assert YT._connect(c, mock, a)[1].status_code == 200
    sha_b = env["assets"].add(os.urandom(CHUNK_QUANTUM + 21))
    job_b = YT._submit(c, ACC_B, sha=sha_b).json()  # created by an unscoped publisher
    denied = YT._submit(c, ACC_B, headers=H_SC, sha=env["assets"].add(os.urandom(CHUNK_QUANTUM + 22)))
    assert denied.status_code == 403 and denied.json()["error_code"] == "ACCOUNT_SCOPE_DENIED"
    mine = YT._submit(c, ACC_A, headers=H_SC, sha=env["assets"].add(os.urandom(CHUNK_QUANTUM + 23)))
    assert mine.status_code == 201, mine.text
    for path in ("", "/history"):
        r = c.get(f"/sandbox/v1/publishing/jobs/{job_b['job_id']}{path}", headers=H_SC)
        assert r.status_code == 403 and r.json()["error_code"] == "ACCOUNT_SCOPE_DENIED"
    for verb, body in (("execute", None), ("cancel", {"reason": "not mine"})):
        r = c.post(f"/sandbox/v1/publishing/jobs/{job_b['job_id']}/{verb}", headers=H_SC, json=body)
        assert r.status_code == 403 and r.json()["error_code"] == "ACCOUNT_SCOPE_DENIED", (verb, r.text)
    assert _start(c, job_b["job_id"], H_SC).json()["error_code"] == "ACCOUNT_SCOPE_DENIED"
    listed = c.get("/sandbox/v1/publishing/jobs", headers=H_SC).json()["items"]
    assert listed and {j["account_id"] for j in listed} == {ACC_A}
    for path in (f"/accounts/{ACC_B}/health", f"/accounts/{ACC_B}/analytics/snapshots"):
        r = c.get(f"/sandbox/v1/youtube{path}", headers=H_SC)
        assert r.status_code == 403 and r.json()["error_code"] == "ACCOUNT_SCOPE_DENIED", path
    for path, body in ((f"/accounts/{ACC_B}/oauth/start", {}), (f"/accounts/{ACC_B}/revoke", {"reason": "no no"}),
                       (f"/accounts/{ACC_B}/refresh", None)):
        assert c.post(f"/sandbox/v1/youtube{path}", headers=H_SC, json=body).status_code == 403, path
    assert c.get(f"/sandbox/v1/youtube/accounts/{ACC_A}/health", headers=H_SC).status_code == 200
    conns = c.get("/sandbox/v1/youtube/connections", headers=H_SC).json()["items"]
    assert conns and {x["account_id"] for x in conns} == {ACC_A}
    # WhatsApp
    wa = c.get(f"/sandbox/v1/whatsapp/accounts/{WA_B}", headers=H_SC)
    assert wa.status_code == 403 and wa.json()["error_code"] == "ACCOUNT_SCOPE_DENIED"
    assert c.get(f"/sandbox/v1/whatsapp/accounts/{WA_A}", headers=H_SC).status_code == 200
    assert {x["account_id"] for x in c.get("/sandbox/v1/whatsapp/accounts", headers=H_SC).json()["items"]} <= {WA_A}
    kill = c.post("/sandbox/v1/whatsapp/kill-switch", headers=H_SC,
                  json={"scope": "account", "account_id": WA_B, "engaged": True, "reason": "not mine"})
    assert kill.status_code == 403
    release = c.post("/sandbox/v1/whatsapp/kill-switch", headers=H_SC,
                     json={"scope": "tenant", "engaged": False, "reason": "release all"})
    assert release.status_code == 403  # an account-scoped member cannot release a tenant-wide switch


# ---- 3. platform administrator --------------------------------------------------------------------------------
def test_platform_admin_cross_tenant_reads_and_safety_actions_are_audited(env, admin_engine):
    c, mock = env["client"], env["mock"]
    acct = YT._account(admin_engine, "m39j-padmin-acct")
    assert YT._connect(c, mock, acct)[1].status_code == 200
    job = YT._submit(c, acct, sha=env["assets"].add(os.urandom(CHUNK_QUANTUM + 31))).json()
    own = c.get("/sandbox/v1/publishing/jobs", headers=H_PA).json()["items"]
    assert own == []  # without tenant_id the platform admin is in the operator tenant: no client data
    jobs = c.get(f"/sandbox/v1/publishing/jobs?tenant_id={T1}", headers=H_PA)
    assert jobs.status_code == 200 and job["job_id"] in {j["job_id"] for j in jobs.json()["items"]}
    assert c.get(f"/sandbox/v1/publishing/jobs/{job['job_id']}/history?tenant_id={T1}", headers=H_PA).status_code == 200
    assert c.get(f"/sandbox/v1/youtube/connections?tenant_id={T1}", headers=H_PA).status_code == 200
    assert c.get(f"/sandbox/v1/youtube/accounts/{acct}/health?tenant_id={T1}", headers=H_PA).status_code == 200
    # a non-platform principal can never name another client
    assert c.get(f"/sandbox/v1/publishing/jobs?tenant_id={T1}", headers=H_NA).json()["error_code"] == "SCOPE_DENIED"
    assert c.get("/sandbox/v1/publishing/jobs?tenant_id=no-such-client", headers=H_PA).status_code == 404
    # execute/start are not reachable cross-tenant (no tenant_id parameter; the admin's own tenant has no such job)
    assert c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute?tenant_id={T1}", headers=H_PA
                  ).status_code == 404
    assert _start(c, job["job_id"], H_PA).status_code == 403
    cancel = c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/cancel?tenant_id={T1}", headers=H_PA,
                    json={"reason": "platform safety stop"})
    assert cancel.status_code == 200 and cancel.json()["state"] == "CANCELLED"
    rv = c.post(f"/sandbox/v1/youtube/accounts/{acct}/revoke?tenant_id={T1}", headers=H_PA,
                json={"reason": "platform safety stop"})
    assert rv.status_code == 200 and rv.json()["status"] == "revoked"
    with admin_engine.connect() as a:
        n = {t: a.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id=:t AND"
                               " event->'envelope'->>'event_type'='platform.publishing_access'"), {"t": t}).scalar()
             for t in (OP, T1)}
        actions = a.execute(text("SELECT event->'detail'->>'action' FROM audit_log WHERE tenant_id=:t AND"
                                 " event->'envelope'->>'event_type'='platform.publishing_access'"), {"t": OP}
                            ).scalars().all()
    assert n[OP] >= 6 and n[T1] >= 6 and {"jobs.cancel", "youtube.revoke", "jobs.list"} <= set(actions)


# ---- 4. invitations, sign-offs ------------------------------------------------------------------------------------
def _admin(tenant=T1) -> Principal:
    return Principal(actor_id=f"m39j-admin-{tenant}", roles=frozenset({"tenant_admin"}), human=True,
                     scope=Scope(tenant_id=tenant, brand_id=None, property_id=None))


def test_invitation_idempotency_replay_never_reveals_the_token(db, settings, env):
    from brain_nexus.core.clients import ClientError
    from brain_nexus.core.invitations import InvitationStore

    st = InvitationStore(db, settings)
    body = {"actor_id": f"m39j-inv-{uuid.uuid4().hex[:8]}", "display_name": "Invitee", "roles": ["brand_editor"],
            "brand_id": None, "account_ids": None, "email": "invitee@example.test", "subject": None,
            "expires_in_hours": 24}
    key = f"inv-{uuid.uuid4()}"
    first = st.create(_admin(), T1, body, idempotency_key=key)
    assert first["token"] and first["replayed"] is False
    again = st.create(_admin(), T1, body, idempotency_key=key)
    assert again["replayed"] is True and again["token"] is None
    assert again["invitation_id"] == first["invitation_id"]
    with pytest.raises(ClientError) as e:
        st.create(_admin(), T1, {**body, "display_name": "Someone else"}, idempotency_key=key)
    assert e.value.code == "IDEMPOTENCY_CONFLICT"
    with pytest.raises(ClientError) as e:  # without a key the existing invitee is still refused
        st.create(_admin(), T1, body)
    assert e.value.code in ("INVITATION_EXISTS", "MEMBER_EXISTS")


def test_accept_start_has_a_client_wide_limit(db, settings, monkeypatch, admin_engine):
    from brain_nexus.core.clients import ClientError
    from brain_nexus.core.invitations import InvitationStore

    tid = f"m39j-lim-{uuid.uuid4().hex[:6]}"
    with admin_engine.begin() as a:
        a.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, 'limit test')"), {"t": tid})
    monkeypatch.setenv("BN_INVITE_CLIENT_STARTS_PER_WINDOW", "5")
    st = InvitationStore(db, settings)
    for _ in range(5):
        st.record_start(tid)
    with pytest.raises(ClientError) as e:
        st.record_start(tid)
    assert e.value.status == 429 and e.value.code == "INVITE_START_RATE_LIMITED"
    st.record_start(T2)  # another client is unaffected
    st.record_start("no-such-client")  # unknown clients record nothing (no invented chains)
    with admin_engine.connect() as a:
        rows = a.execute(text("SELECT outcome, count(*) FROM client_invitation_attempts WHERE tenant_id=:t"
                              " GROUP BY outcome"), {"t": tid}).all()
    assert dict(rows) == {"started": 5}  # a refused start never consumes the acceptance-refusal budget


def test_signoff_records_the_session_handle_and_history_uses_ms_z(db, settings, env, admin_engine):
    from brain_nexus.core import approval_decision as AD

    aid = uuid.uuid4()
    sha = "ab" * 32
    with admin_engine.begin() as a:
        a.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256,"
            " author_id, risk_class, level, decision, source, synthetic, expires_at) VALUES (:i, :t, :b, :p, 'asset',"
            " :h, 'author-y', 'standard', 'L2_human', 'PENDING', 'SYNTHETIC', true, now() + interval '1 hour')"),
            {"i": aid, "t": T1, "b": B, "p": P_STD, "h": sha})
    p = Principal(actor_id="m39j-approver", roles=frozenset({"sandbox_approver"}), human=True,
                  scope=Scope(tenant_id=T1, brand_id=B, property_id=None), session_id="0123456789abcdef01234567")
    with db.scoped(T1, B) as conn:
        row = AD.load(conn, aid, lock=True)
        out = AD.decide(conn, p, row, "approve", asset_hash=sha)
    assert out.decision in ("GO", "PENDING")
    with admin_engine.connect() as a:
        assert a.execute(text("SELECT session_id FROM approval_signoffs WHERE approval_id=:a"), {"a": aid}
                         ).scalar_one() == "0123456789abcdef01234567"
    r = env["client"].get(f"/sandbox/v1/approvals/{aid}/signoffs", headers=H_AP)
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["history"] and all(MS_Z.match(h["signed_at"]) and MS_Z.match(h["expires_at"]) for h in v["history"])
    assert v["requirement"]["signers"] and all(MS_Z.match(s["signed_at"]) for s in v["requirement"]["signers"])


# ---- 5. schedules -------------------------------------------------------------------------------------------------
def _schedule(admin_engine, account_id: str | None, *, status="active", reason=None) -> str:
    auto, sid = uuid.uuid4(), uuid.uuid4()
    with admin_engine.begin() as a:
        a.execute(text("INSERT INTO automations (automation_id, tenant_id, brand_id, name, template_id, status,"
                       " created_by) VALUES (:a, :t, :b, 'm39j', 'tpl-m39j', 'active', 'test') ON CONFLICT DO NOTHING"),
                  {"a": auto, "t": T1, "b": B})
        a.execute(text("INSERT INTO automation_schedules (schedule_id, tenant_id, brand_id, automation_id, account_id,"
                       " kind, spec, timezone, status, status_reason, created_by) VALUES (:s, :t, :b, :a, :acc, 'daily',"
                       " CAST(:sp AS jsonb), 'UTC', :st, :r, 'test')"),
                  {"s": sid, "t": T1, "b": B, "a": auto, "acc": account_id, "sp": '{"times": ["06:00"]}',
                   "st": status, "r": reason})
    return str(sid)


def _sched(admin_engine, sid):
    with admin_engine.connect() as a:
        return a.execute(text("SELECT status, status_reason FROM automation_schedules WHERE schedule_id=:s"),
                         {"s": sid}).one()


def test_cascade_paused_schedules_resume_when_the_cause_clears(db, settings, env, admin_engine):
    from brain_nexus.core.clients import ClientStore
    from brain_nexus.publishing.accounts import AccountStore

    acct = YT._account(admin_engine, "m39j-sched", status="connected_synthetic")
    auto_s = _schedule(admin_engine, acct)
    human_paused = _schedule(admin_engine, acct, status="paused", reason=None)
    escalated = _schedule(admin_engine, acct, status="paused", reason="ESCALATED_CONSECUTIVE_FAILURES")
    admin = Principal(actor_id="m39j-admin", roles=frozenset({"tenant_admin", "publisher"}), human=True,
                      scope=Scope(tenant_id=T1, brand_id=None, property_id=None))
    accounts = AccountStore(db, settings)
    with admin_engine.connect() as a:
        v = a.execute(text("SELECT version FROM social_accounts WHERE account_id=:a"), {"a": acct}).scalar_one()
    out = accounts.transition(admin, None, acct, "suspended", v, "client asked to pause")
    assert _sched(admin_engine, auto_s) == ("paused", "CASCADE:ACCOUNT_SUSPENDED")
    # brand paused while the account is suspended: resuming the account alone is not enough
    clients = ClientStore(db, settings)
    with admin_engine.connect() as a:
        bv = a.execute(text("SELECT version FROM brands WHERE brand_id=:b"), {"b": B}).scalar_one()
    br = clients.update_brand(admin, T1, B, {"status": "paused", "expected_version": bv})
    out = accounts.transition(admin, None, acct, "connected_synthetic", out["version"], "resume account")
    assert _sched(admin_engine, auto_s) == ("paused", "CASCADE:ACCOUNT_SUSPENDED")  # brand still paused
    clients.update_brand(admin, T1, B, {"status": "active", "expected_version": br["version"]})
    assert _sched(admin_engine, auto_s) == ("active", None)  # every cause cleared -> resumed
    assert _sched(admin_engine, human_paused) == ("paused", None)  # a human pause is never lifted here
    assert _sched(admin_engine, escalated) == ("paused", "ESCALATED_CONSECUTIVE_FAILURES")
    with admin_engine.connect() as a:
        assert a.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id=:t AND"
                              " event->'envelope'->>'event_type'='automation.schedule_auto_resumed' AND"
                              " event->'detail'->>'schedule_id'=:s"), {"t": T1, "s": auto_s}).scalar() == 1


def test_youtube_revoke_pauses_and_reconnect_resumes(env, admin_engine):
    c, mock = env["client"], env["mock"]
    acct = YT._account(admin_engine, "m39j-ytsched")
    assert YT._connect(c, mock, acct, seed="m39j-ytsched-channel")[1].status_code == 200
    sid = _schedule(admin_engine, acct)
    rv = c.post(f"/sandbox/v1/youtube/accounts/{acct}/revoke", headers=H, json={"reason": "rotate"})
    assert rv.status_code == 200 and rv.json()["status"] == "revoked"
    assert _sched(admin_engine, sid) == ("paused", "CASCADE:YOUTUBE_REVOKED")
    assert YT._connect(c, mock, acct, seed="m39j-ytsched-channel")[1].status_code == 200
    assert _sched(admin_engine, sid) == ("active", None)
