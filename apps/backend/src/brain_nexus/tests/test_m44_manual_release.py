"""Manual release of one WhatsApp update (Mission 44, PROPOSED ADR-0075): closed by default, and each refusal on its own.

The steps run at the service level with a staging configuration on the throwaway database: over HTTP this installation is a
test one and the gate is closed. Nothing is ever sent; a "post" here is a row in the throwaway database.
"""

from __future__ import annotations

import hashlib
import io
import json
import uuid
import zipfile
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.app import create_app
from brain_nexus.config.settings import SettingsError, load_settings
from brain_nexus.core import release_manifest as RM
from brain_nexus.core.authz import DevTokenAuthenticator, Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.core.content_items import ContentCenter
from brain_nexus.publishing import manual_release as MR
from brain_nexus.publishing.engine.factory import build_services
from brain_nexus.publishing.engine.service import EngineError
from brain_nexus.publishing.whatsapp import config as wc
from brain_nexus.publishing.whatsapp.mock_transport import MockGatewayTransport
from brain_nexus.tests import test_m39_wa_api as WA
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.m44_support import UPLOADS, cleared_build

B, PROP, PROP_REG, OTHER = "brand-m44rel", "prop-m44rel", "prop-m44rel-reg", "tenant-m44rel-other"
CHANNEL = "https://whatsapp.com/channel/0029VaRelease0001"
OPEN_ENV = {"BN_ENV": "staging", MR.SWITCH: "1"}
USERS = {n: str(uuid.uuid4()) for n in ("author", "approver", "finance", "publisher", "reviewer", "go", "second")}
ROLES = {"publisher": "publisher", "second": "publisher", "reviewer": "release_reviewer", "go": "release_human",
         "author": "publisher", "approver": "release_reviewer"}
EV = {"evidence_ref": "vault:release/t47-record", "evidence_sha256": "e" * 64}


def who(name: str, *roles: str, **kw) -> Principal:
    base = {"actor_id": f"m44rel-{name}", "roles": frozenset(roles or (ROLES[name],)), "human": True, "user_id": USERS[name],
            "session_id": f"s-{name}", "scope": Scope(tenant_id=T1, brand_id=B, property_id=None)}
    return Principal(**{**base, **kw})


@pytest.fixture(scope="module")
def env(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants VALUES (:t, 'Another client') ON CONFLICT DO NOTHING"), {"t": OTHER})
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand M44 release (tests)') ON CONFLICT DO NOTHING"), {"b": B, "t": T1})
        for p, risk in ((PROP, "STANDARD"), (PROP_REG, "REGULATED")):
            c.execute(text("INSERT INTO properties VALUES (:p, :t, :b, :p, :r) ON CONFLICT DO NOTHING"),
                      {"p": p, "t": T1, "b": B, "r": risk})
    mock, assets = MockGatewayTransport(), WA.DictAssets()
    services = build_services(db, replace(settings, env="staging"), assets=assets, whatsapp_transport=mock,
                              whatsapp_config=wc.load_whatsapp_config({"BN_ENV": "test"}.get))
    services.release.environ = OPEN_ENV
    with cleared_build(admin_engine, T1, B, [(p, x) for p in (PROP, PROP_REG) for x in ("whatsapp", "youtube")]):
        yield {"s": services, "rel": services.release, "mock": mock, "assets": assets}


@pytest.fixture(autouse=True)
def clean(admin_engine):
    """These records cannot be deleted by design; other files of the run count real rows and go below this migration."""
    yield
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for t in (*UPLOADS, "manual_release_decisions", "manual_releases"):
            c.execute(text(f"DELETE FROM {t}"))
        c.execute(text("DELETE FROM internal_test_clients WHERE tenant_id=:t"), {"t": T1})
        for t in ("publish_records", "whatsapp_send_ledger", "youtube_upload_sessions", "publication_job_events", "publication_jobs"):
            c.execute(text(f"DELETE FROM {t} WHERE brand_id=:b"), {"b": B})


def item(env, admin_engine, *, prop=PROP, words=None, answers=("provider",), signers=("approver",), account=None, sha=None,
         media="none", user_ids=True, author="agent:A15", kind="HUMAN_PUBLICATION", draft=()):
    """An update a person approved for publication, waiting as a job: (job id, hash of the file or text)."""
    words = words or f"Weekly note {uuid.uuid4().hex}"
    sha = sha or hashlib.sha256(words.encode()).hexdigest()
    aid, eid = uuid.uuid4(), uuid.uuid4()
    picture = sha if media != "none" else _file(admin_engine, synthetic=False, source="manual_upload", cleared=False)
    reg = prop == PROP_REG
    account = account or WA._wa_account(admin_engine, f"m44rel-{uuid.uuid4().hex[:8]}", brand=B, prop=prop)
    with admin_engine.begin() as c:
        c.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256, author_id,"
            " approver_id, approver_role, approver_human, approver_kind, risk_class, level, decision, source, synthetic) VALUES (:a, :t, :b,"
            " :p, :s, :h, :au, 'm44rel-approver', 'sandbox_approver', true, :kind, :r, :l, 'GO', 'SYNTHETIC', true)"),
            {"a": aid, "t": T1, "b": B, "p": prop, "s": f"brain:{eid}:note", "h": sha, "au": author, "kind": kind,
             "r": "regulated" if reg else "standard", "l": "L4_qualified_human" if reg else "sandbox_review"})
        for n in signers:
            cap = "financial" if n == "finance" else "content"
            c.execute(text(
                "INSERT INTO approval_signoffs (signoff_id, tenant_id, brand_id, approval_id, approver_actor_id, approver_user_id,"
                " human_key, approver_human, roles, capacity, decision, asset_sha256, content_version, policy, expires_at) VALUES"
                " (:i, :t, :b, :a, :ac, :u, :k, true, :r, :c, 'approve', :h, 1, 'single_independent', now() + interval '1 day')"),
                {"i": uuid.uuid4(), "t": T1, "b": B, "a": aid, "ac": f"m44rel-{n}", "u": USERS[n] if user_ids else None,
                 "k": f"user:{USERS[n]}", "c": cap, "h": sha,
                 "r": ["financial_reviewer" if cap == "financial" else "sandbox_approver"]})
        c.execute(text(
            "INSERT INTO brain_executions (execution_id, tenant_id, brand_id, property_id, actor_id, correlation_id,"
            " idempotency_key, request_sha256, temporal_workflow_id, spec_workflow_id, status, objective, result, approval_id)"
            " VALUES (:e, :t, :b, :p, 'agent:run', 'c', :k, :h, :k, 'W12', 'AWAITING_APPROVAL',"
            " '{\"kind\": \"production_run_b9c\"}', CAST(:r AS jsonb), :a)"),
            {"e": eid, "t": T1, "b": B, "p": prop, "k": f"m44rel-{eid}", "h": "0" * 64, "a": aid,
             "r": json.dumps({"steps": [{"provenance": {"answer_source": x}} for x in answers],
                              "state": {"approval_id": str(aid), "payload_sha256": sha, "draft_wording": list(draft)},
                              "stages": [{"media": [{"asset_sha256": picture, "synthetic": False}]}]})})
    content = {"text": words, "media_type": media, **({"media_sha256": sha} if media != "none" else {})}
    _, job = env["s"].engine.submit(who("publisher"), idempotency_key=f"k-{uuid.uuid4()}", account_id=account, asset_sha256=sha,
                                    fmt="channel_update", content=content, approval_id=str(aid))
    return job["job_id"], sha


def shown(rel, job_id: str) -> dict:
    p = rel.package(who("publisher"), job_id)[0]
    return {"asset_sha256": p["asset_sha256"], "content_sha256": p["content_sha256"]}


def request(env, job_id, name="publisher"):
    return env["rel"].request(who(name), job_id, channel_url=CHANNEL, reason="first controlled post")["release_id"]


def upto(env, job_id: str, state: str) -> str:
    rel, seen = env["rel"], shown(env["rel"], job_id)
    rid = request(env, job_id)
    if state in ("REVIEWED", "GO", "PLACED"):
        rel.review(who("reviewer"), rid, **seen, **EV, reason="reviewed")
    if state in ("GO", "PLACED"):
        rel.go(who("go"), rid, **seen, **EV, reason="GO for one post")
    if state == "PLACED":
        rel.place(who("publisher"), rid, **seen, reason="posting now")
    return rid


def refused(fn, code: str, *a, **kw):
    with pytest.raises((MR.ReleaseError, EngineError)) as e:
        fn(*a, **kw)
    assert e.value.code == code, (e.value.code, str(e.value))
    return e.value


def releases(admin_engine) -> int:
    with admin_engine.connect() as c:
        return c.execute(text("SELECT count(*) FROM manual_releases")).scalar_one()


# ---- closed by default -----------------------------------------------------------------------------------------
@pytest.mark.parametrize(("env_name", "environ", "why"), [
    ("test", {"BN_ENV": "test", MR.SWITCH: "1"}, ["NOT_DEPLOYED"]),
    ("development", {"BN_ENV": "development", MR.SWITCH: "1"}, ["NOT_DEPLOYED"]),
    ("staging", {"BN_ENV": "staging"}, ["SWITCHED_OFF"]),
    ("staging", {"BN_ENV": "staging", MR.SWITCH: "true"}, ["SWITCHED_OFF"]),
    ("staging", {"BN_ENV": "development", MR.SWITCH: "1"}, ["NOT_DEPLOYED"]),
    ("development", {}, ["NOT_DEPLOYED", "SWITCHED_OFF"]),
])
def test_the_gate_is_closed_unless_a_deployed_installation_switches_it_on(settings, env_name, environ, why):
    assert MR.closed_reasons(replace(settings, env=env_name), environ) == why


def test_every_step_is_refused_while_closed(env, admin_engine):
    job, _ = item(env, admin_engine)
    shut = MR.ManualRelease(env["s"].engine, env["s"].whatsapp_adapter, environ={"BN_ENV": "staging"})
    x = str(uuid.uuid4())
    seen = {"asset_sha256": "a" * 64, "content_sha256": "b" * 64, "reason": "why"}
    for call in (lambda: shut.request(who("publisher"), job, channel_url=CHANNEL, reason="why"),
                 lambda: shut.review(who("reviewer"), x, **seen, **EV), lambda: shut.go(who("go"), x, **seen, **EV),
                 lambda: shut.place(who("publisher"), x, **seen), lambda: shut.not_placed(who("publisher"), x, reason="why"),
                 lambda: shut.revoke(who("go"), x, reason="why"),
                 lambda: shut.receipt(who("publisher"), x, placement_url=f"{CHANNEL}/1", asset_sha256="a" * 64, note="why",
                                      observed_at=datetime.now(timezone.utc))):
        assert refused(call, "MANUAL_RELEASE_CLOSED").details == {"reasons": ["SWITCHED_OFF"]}
    assert releases(admin_engine) == 0


def test_the_live_publishing_switch_stays_refused(monkeypatch):
    monkeypatch.setenv("BN_LIVE_PUBLISHING", "1")
    with pytest.raises(SettingsError):
        load_settings()


# ---- the whole way ---------------------------------------------------------------------------------------------
def test_a_server_whose_build_nobody_cleared_opens_nothing(env, admin_engine, monkeypatch):
    job, _ = item(env, admin_engine)
    rid = upto(env, job, "GO")
    monkeypatch.setattr(RM, "status", lambda: {"state": "UNSIGNED", "text": "", "manifest": None, "signed_at": None, "key_id": None})
    refused(env["rel"].place, "RELEASE_NOT_CLEARED", who("publisher"), rid, **shown(env["rel"], job), reason="posting now")


def test_one_update_from_request_to_history(env, admin_engine):
    rel, engine = env["rel"], env["s"].engine
    job, sha = item(env, admin_engine)
    before = rel.package(who("publisher"), job)[0]
    assert not before["may_post"] and before["notes"][0].startswith("DO NOT POST")
    rid = upto(env, job, "GO")
    assert not rel.package(who("publisher"), job)[0]["may_post"]  # a GO is not yet the work order
    # the engine keeps off a job a person is about to post
    assert engine.execute(who("publisher"), job)["last_code"] == "MANUAL_RELEASE_OPEN"
    placed = rel.place(who("publisher"), rid, **shown(rel, job), reason="posting now")
    assert placed["state"] == "PLACED" and rel.package(who("publisher"), job)[0]["may_post"]
    refused(rel.place, "RELEASE_STATE", who("publisher"), rid, **shown(rel, job), reason="once more")
    refused(engine.resolve, "MANUAL_RELEASE_OPEN", who("publisher"), job, published=False, platform_ref=None, reason="try again")
    refused(engine.execute, "RECONCILIATION_REQUIRED", who("publisher"), job)
    assert engine.reconcile(who("publisher"), job)["state"] == "RECONCILE_REQUIRED"
    now = datetime.now(timezone.utc)
    done = {"placement_url": f"{CHANNEL}/101", "observed_at": now, "asset_sha256": sha, "note": "seen in the channel"}
    for change, code in (({"placement_url": "https://whatsapp.com/channel/0029VaOther00000/101"}, "PLACEMENT_URL_INVALID"),
                         ({"placement_url": CHANNEL}, "PLACEMENT_URL_INVALID"), ({"asset_sha256": "0" * 64}, "ASSET_HASH_MISMATCH"),
                         ({"observed_at": now + timedelta(hours=1)}, "OBSERVED_AT_INVALID"),
                         ({"observed_at": now - timedelta(days=1)}, "OBSERVED_AT_INVALID")):
        refused(rel.receipt, code, who("publisher"), rid, **{**done, **change})
    refused(rel.receipt, "NOT_THE_PUBLISHER", who("second"), rid, **done)
    closed = rel.receipt(who("publisher"), rid, **done)
    assert (closed["state"], closed["outcome"]) == ("CLOSED", "PUBLISHED")
    assert [d["kind"] for d in closed["decisions"]] == ["REQUEST", "REVIEW", "GO", "PLACE", "RECEIPT"]
    j = engine.get(who("publisher"), job)
    assert (j["state"], j["synthetic"], j["platform_ref"], j["live_enabled"]) == ("PUBLISHED", False, f"{CHANNEL}/101", False)
    assert j["receipt"]["source"] == "MANUAL_ADMIN_ATTESTED" and j["receipt"]["synthetic"] is False
    with admin_engine.connect() as c:
        row = c.execute(text("SELECT mode, decision, synthetic, delivery_ref FROM publish_records WHERE idempotency_key=:k"),
                        {"k": f"release:{rid}"}).one()
        audit = c.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id=:t AND event->'envelope'->>'event_type' ="
                               " 'publication.manual_release_opened' AND event->'envelope'->>'idempotency_key'=:k"),
                          {"t": T1, "k": f"release:{rid}"}).scalar_one()
    assert tuple(row) == ("live", "ALLOW", False, f"{CHANNEL}/101") and audit == 1
    assert not env["mock"].sent  # nothing went to the gateway
    # the same text can never be released to this channel a second time
    account = j["account_id"]
    with pytest.raises(EngineError) as e:
        engine.submit(who("publisher"), idempotency_key=f"k-{uuid.uuid4()}", account_id=account, asset_sha256=sha,
                      fmt="channel_update", content=j["content"], approval_id=j["approval_id"])
    assert e.value.code == "DUPLICATE_PUBLICATION"
    _, again = engine.submit(who("publisher"), idempotency_key=f"k-{uuid.uuid4()}", account_id=account, asset_sha256=sha,
                             fmt="channel_update", content=j["content"], content_version=2, approval_id=j["approval_id"])
    refused(rel.request, "ALREADY_PUBLISHED", who("publisher"), again["job_id"], channel_url=CHANNEL, reason="again")


def test_a_post_shows_in_the_publishing_history_and_a_practice_delivery_does_not(env, db, admin_engine, settings):
    job, sha = item(env, admin_engine)
    center = ContentCenter(db, settings)
    admin = who("publisher", "tenant_admin")
    seen = lambda: json.dumps(center.published(admin)["items"], default=str)  # noqa: E731
    assert job not in seen()
    rid = upto(env, job, "PLACED")
    assert job not in seen()  # a work order is not a publication
    env["rel"].receipt(who("publisher"), rid, placement_url=f"{CHANNEL}/7", observed_at=datetime.now(timezone.utc),
                       asset_sha256=sha, note="seen")
    assert f"{CHANNEL}/7" in seen()


def test_not_posted_closes_the_job_and_frees_the_place(env, admin_engine):
    job, _ = item(env, admin_engine)
    rid = upto(env, job, "PLACED")
    refused(env["rel"].not_placed, "NOT_THE_PUBLISHER", who("second"), rid, reason="not me")
    refused(env["rel"].revoke, "RELEASE_STATE", who("go"), rid, reason="too late: it may be public")
    r = env["rel"].not_placed(who("publisher"), rid, reason="the preview was wrong")
    assert (r["state"], r["outcome"]) == ("CLOSED", "NOT_PLACED")
    assert env["s"].engine.get(who("publisher"), job)["state"] == "FAILED_TERMINAL"
    assert request(env, item(env, admin_engine)[0])


# ---- people ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("change", "code"), [
    ({"human": False}, "SIGNED_IN_PERSON_REQUIRED"),
    ({"user_id": None}, "SIGNED_IN_PERSON_REQUIRED"),
    ({"session_id": None}, "SIGNED_IN_PERSON_REQUIRED"),
    ({"actor_id": "agent:A15"}, "WORKLOAD_IDENTITY_REFUSED"),
    ({"actor_id": "automation-runner:x"}, "WORKLOAD_IDENTITY_REFUSED"),
    ({"roles": frozenset({"publisher", "agent"})}, "WORKLOAD_IDENTITY_REFUSED"),
    ({"roles": frozenset({"client_viewer"})}, "FORBIDDEN"),
    ({"roles": frozenset({"tenant_admin", "brand_editor", "platform_admin"})}, "RELEASE_ROLE_REQUIRED"),
])
def test_only_a_signed_in_person_with_the_role_takes_part(env, admin_engine, change, code):
    job, _ = item(env, admin_engine)
    refused(env["rel"].request, code, who("publisher", **change), job, channel_url=CHANNEL, reason="why")
    assert releases(admin_engine) == 0


@pytest.mark.parametrize("name", ["publisher", "approver", "author"])
def test_the_reviewer_is_independent(env, admin_engine, name):
    author = "m44rel-author"
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO users (user_id, issuer, subject) VALUES (:u, 'https://idp.test', :s) ON CONFLICT DO NOTHING"),
                  {"u": USERS["author"], "s": USERS["author"]})
        c.execute(text("INSERT INTO tenant_memberships (user_id, tenant_id, brand_id, actor_id, roles, kind, created_by) SELECT"
                       " :u, :t, :b, :a, '{publisher}', 'internal', 'test' WHERE NOT EXISTS (SELECT 1 FROM tenant_memberships"
                       " WHERE actor_id=:a)"), {"u": USERS["author"], "t": T1, "b": B, "a": author})
    job, _ = item(env, admin_engine, author=author)
    rid, seen = request(env, job), shown(env["rel"], job)
    refused(env["rel"].review, "SAME_PERSON", who(name, "release_reviewer"), rid, **seen, **EV, reason="mine")


@pytest.mark.parametrize("name", ["publisher", "reviewer"])
def test_another_person_gives_the_go(env, admin_engine, name):
    job, _ = item(env, admin_engine)
    rid = upto(env, job, "REVIEWED")
    refused(env["rel"].go, "SAME_PERSON", who(name, "release_human"), rid, **shown(env["rel"], job), **EV, reason="mine")


@pytest.mark.parametrize("name", ["reviewer", "go"])
def test_another_person_posts(env, admin_engine, name):
    job, _ = item(env, admin_engine)
    rid = upto(env, job, "GO")
    refused(env["rel"].place, "SAME_PERSON", who(name, "publisher"), rid, **shown(env["rel"], job), reason="mine")


def test_two_accounts_of_one_person_are_one_person(env, admin_engine):
    job, _ = item(env, admin_engine)
    rid = upto(env, job, "REVIEWED")
    twin = who("reviewer", "release_human", actor_id="m44rel-another-name", session_id="s-other")
    refused(env["rel"].go, "SAME_PERSON", twin, rid, **shown(env["rel"], job), **EV, reason="mine")


def test_the_database_itself_keeps_people_steps_and_expiry(env, admin_engine):
    job, _ = item(env, admin_engine)
    rid = upto(env, job, "REVIEWED")
    q = "UPDATE manual_releases SET {} WHERE release_id=:r"
    for change in ("state='GO', go_by='x', go_key=reviewer_key", "state='GO', go_by='x', go_key=requester_key",
                   "state='PLACED', go_by='x', go_key='user:x', placer_key='user:y'", "asset_sha256=repeat('0', 64)",
                   "channel_url='https://whatsapp.com/channel/0029VaOther00000'", "expires_at=expires_at + interval '1 hour'",
                   "state='EXPIRED'", "state='CLOSED', outcome='PUBLISHED'"):
        with pytest.raises(DBAPIError), admin_engine.begin() as c:
            c.execute(text(q.format(change)), {"r": rid})
    for q in ("DELETE FROM manual_releases", "DELETE FROM manual_release_decisions", "UPDATE manual_release_decisions SET reason='x y'",
              "UPDATE publication_jobs SET synthetic=false WHERE job_id=:j"):
        with pytest.raises(DBAPIError), admin_engine.begin() as c:
            c.execute(text(q), {"j": job} if ":j" in q else {})


# ---- the item --------------------------------------------------------------------------------------------------
def test_the_exact_text_file_and_channel_are_released(env, admin_engine):
    rel = env["rel"]
    job, sha = item(env, admin_engine)
    for bad in ("https://example.com/channel/0029VaRelease0001", CHANNEL + "/5", CHANNEL + " ", "http://whatsapp.com/channel/0029VaRelease0001"):
        refused(rel.request, "CHANNEL_URL_INVALID", who("publisher"), job, channel_url=bad, reason="why")
    rid, seen = request(env, job), shown(rel, job)
    refused(rel.review, "CONTENT_CHANGED", who("reviewer"), rid, **{**seen, "content_sha256": "0" * 64}, **EV, reason="old page")
    refused(rel.review, "CONTENT_CHANGED", who("reviewer"), rid, **{**seen, "asset_sha256": "0" * 64}, **EV, reason="old page")
    refused(rel.review, "SYNTHETIC_EVIDENCE", who("reviewer"), rid, **seen, evidence_ref="synthetic-review", evidence_sha256="e" * 64,
            reason="not real")
    other, _ = item(env, admin_engine, words="Text that was changed after approval", sha=hashlib.sha256(b"approved").hexdigest())
    rel.revoke(who("go"), rid, reason="stop")
    refused(rel.request, "ASSET_HASH_MISMATCH", who("publisher"), other, channel_url=CHANNEL, reason="why")


@pytest.mark.parametrize("answers", [(), ("mock_synthetic_template",), ("provider", "mock_adapter"), ("deterministic_fallback",)])
def test_practice_text_is_never_released(env, admin_engine, answers):
    job, _ = item(env, admin_engine, answers=answers)
    refused(env["rel"].request, "SYNTHETIC_ITEM", who("publisher"), job, channel_url=CHANNEL, reason="why")


def test_only_a_version_approved_for_publication_is_released(env, admin_engine):
    for change, code in (({"kind": "SANDBOX_SYNTHETIC"}, "NOT_APPROVED_FOR_PUBLICATION"), ({"draft": ["hi disclaimer"]}, "DRAFT_WORDING")):
        job, _ = item(env, admin_engine, **change)
        refused(env["rel"].request, code, who("publisher"), job, channel_url=CHANNEL, reason="why")
    job, _ = item(env, admin_engine)  # and a stand-in that enters the piece later stops the next step
    rid, seen = request(env, job), shown(env["rel"], job)
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE media_assets SET source='synthetic', synthetic=true, license_status='SYNTHETIC' WHERE brand_id=:b"), {"b": B})
    refused(env["rel"].review, "TEST_FIXTURE_NOT_PUBLISHABLE", who("reviewer"), rid, **seen, **EV, reason="reviewed")


def test_a_development_test_client_is_never_released(env, admin_engine):
    job, _ = item(env, admin_engine)
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO internal_test_clients (tenant_id, marked_by) VALUES (:t, 'test')"), {"t": T1})
    refused(env["rel"].request, "DEVELOPMENT_TEST_OUTPUT", who("publisher"), job, channel_url=CHANNEL, reason="why")
    assert env["rel"].package(who("publisher"), job)[0]["may_post"] is False


def _file(admin_engine, *, synthetic: bool, source: str, cleared: bool, sha: str | None = None, mime: str = "image/png",
          prov: dict | None = None) -> str:
    sha = sha or hashlib.sha256(uuid.uuid4().bytes).hexdigest()
    aid = uuid.uuid4()
    prov = {"source": source, "license_status": "SYNTHETIC" if synthetic else "UNKNOWN", "synthetic": synthetic, **(prov or {})}
    with admin_engine.begin() as c:
        c.execute(text(
            "INSERT INTO media_assets (asset_id, tenant_id, brand_id, sha256, backend, storage_key, byte_size, mime_type, source,"
            " license_status, synthetic, provenance, rights_status, retention_days, expires_at, registered_by, registered_human)"
            " VALUES (:a, :t, :b, :s, 'local', 'k', 4, :m, :src, :lic, :syn, CAST(:p AS jsonb), 'BLOCKED', 30,"
            " now() + interval '30 days', 'm44rel', true)"),
            {"a": aid, "t": T1, "b": B, "s": sha, "m": mime, "src": source, "syn": synthetic, "p": json.dumps(prov),
             "lic": prov["license_status"]})
        if cleared:
            c.execute(text(
                "INSERT INTO media_rights_decisions (decision_id, asset_id, tenant_id, brand_id, sha256, decision, uses,"
                " evidence_ref, licensor, reason, decided_by, actor_human) VALUES (:d, :a, :t, :b, :s, 'CLEARED',"
                " '{whatsapp}', 'vault:rights/1', 'the client', 'own picture', 'm44rel-approver', true)"),
                {"d": uuid.uuid4(), "a": aid, "t": T1, "b": B, "s": sha})
    return sha


def test_a_file_must_be_real_in_the_library_and_cleared(env, admin_engine):
    req = env["rel"].request
    for sha, code in ((hashlib.sha256(b"nowhere").hexdigest(), "SYNTHETIC_ITEM"),
                      (_file(admin_engine, synthetic=True, source="synthetic", cleared=False), "SYNTHETIC_ITEM"),
                      (_file(admin_engine, synthetic=False, source="manual_upload", cleared=False), "RIGHTS_NOT_CLEARED")):
        job, _ = item(env, admin_engine, sha=sha, media="image")
        refused(req, code, who("publisher"), job, channel_url=CHANNEL, reason="why")
    sha = _file(admin_engine, synthetic=False, source="manual_upload", cleared=True)
    job, _ = item(env, admin_engine, sha=sha, media="image")
    assert req(who("publisher"), job, channel_url=CHANNEL, reason="why")["asset_sha256"] == sha


def test_approval_and_financial_sign_off_are_needed(env, admin_engine):
    req = env["rel"].request
    job, sha = item(env, admin_engine, user_ids=False)
    refused(req, "APPROVER_NOT_SIGNED_IN", who("publisher"), job, channel_url=CHANNEL, reason="why")
    job, _ = item(env, admin_engine, author="m44rel-nobody-knows")
    refused(req, "AUTHOR_NOT_KNOWN", who("publisher"), job, channel_url=CHANNEL, reason="why")
    job, _ = item(env, admin_engine, prop=PROP_REG)
    refused(req, "FINANCIAL_REVIEW_REQUIRED", who("publisher"), job, channel_url=CHANNEL, reason="why")
    job, _ = item(env, admin_engine)
    with admin_engine.begin() as c:
        c.execute(text("UPDATE approvals SET decision='REVOKED' WHERE approval_id=(SELECT approval_id FROM publication_jobs"
                       " WHERE job_id=:j)"), {"j": job})
    refused(req, "APPROVAL_NOT_GO", who("publisher"), job, channel_url=CHANNEL, reason="why")
    job, _ = item(env, admin_engine, prop=PROP_REG, signers=("approver", "finance"))
    assert req(who("publisher"), job, channel_url=CHANNEL, reason="why")["state"] == "REQUESTED"


def test_kill_switches_stop_every_step(env, admin_engine, kill_switch):
    rel = env["rel"]
    job, _ = item(env, admin_engine)
    with kill_switch("global", "*"):
        refused(rel.request, "KILL_SWITCH", who("publisher"), job, channel_url=CHANNEL, reason="why")
    rid, seen = upto(env, job, "GO"), shown(rel, job)
    with kill_switch("platform", "whatsapp"):
        refused(rel.place, "KILL_SWITCH", who("publisher"), rid, **seen, reason="posting")
    account = env["s"].engine.get(who("publisher"), job)["account_id"]
    admin = who("second", "tenant_admin")
    env["s"].whatsapp.set_kill(admin, scope="account", account_id=account, engaged=True, reason="stop")
    refused(rel.place, "ACCOUNT_KILL_SWITCH", who("publisher"), rid, **seen, reason="posting")


# ---- one canary, short life -------------------------------------------------------------------------------------
def test_one_release_is_open_in_the_whole_installation(env, admin_engine):
    first, _ = item(env, admin_engine)
    second, _ = item(env, admin_engine)
    rid = request(env, first)
    assert "client" not in str(refused(env["rel"].request, "ANOTHER_RELEASE_IS_OPEN", who("publisher"), second,
                                       channel_url=CHANNEL, reason="why"))
    with admin_engine.begin() as c:  # the open one belongs to another client: still one place
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE manual_releases SET tenant_id=:o"), {"o": OTHER})
    refused(env["rel"].request, "ANOTHER_RELEASE_IS_OPEN", who("publisher"), second, channel_url=CHANNEL, reason="why")
    refused(env["rel"].revoke, "NOT_FOUND", who("go"), rid, reason="not mine")
    with admin_engine.begin() as c:  # and when it expires, the place is free again for everybody
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE manual_releases SET created_at=now() - interval '4 days', expires_at=now() - interval '1 day'"))
    assert request(env, second)
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT state FROM manual_releases WHERE release_id=:r"), {"r": rid}).scalar() == "EXPIRED"


def test_a_go_lasts_four_hours_and_expiry_stops_the_next_step(env, admin_engine):
    rel = env["rel"]
    job, _ = item(env, admin_engine)
    rid, seen = upto(env, job, "GO"), shown(rel, job)
    left = datetime.fromisoformat(rel.status(who("publisher"), job)["release"]["expires_at"].replace("Z", "+00:00"))
    assert timedelta(hours=3, minutes=55) < left - datetime.now(timezone.utc) <= timedelta(hours=4)
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE manual_releases SET created_at=now() - interval '2 days', expires_at=now() - interval '1 minute'"))
    refused(rel.place, "RELEASE_EXPIRED", who("publisher"), rid, **seen, reason="posting")
    assert rel.status(who("publisher"), job)["release"]["state"] == "EXPIRED"


# ---- package and HTTP ------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def http(env, db, settings):
    app = create_app(settings=settings, db=db, authn=DevTokenAuthenticator({
        k: {**v, "brand_id": B if v["brand_id"] == WA.B else v["brand_id"]} for k, v in WA.TABLE.items()}))
    app.state.publishing_services = build_services(db, settings, assets=env["assets"], whatsapp_transport=env["mock"],
                                                   whatsapp_config=wc.load_whatsapp_config({"BN_ENV": "test"}.get))
    return TestClient(app)


def test_the_package_holds_exactly_the_approved_text_and_file(env, http, admin_engine):
    data = b"\x89PNG picture"
    sha = env["assets"].add(data)
    words = "First line\nSecond line, with symbols: ₹ – ✓"
    job, _ = item(env, admin_engine, words=words, sha=sha, media="image")
    url = f"{WA.W}/jobs/{job}/package"
    p = http.get(url, headers=WA.H_PUB).json()
    assert p["text"] == words and p["file"]["sha256"] == sha and p["may_post"] is False
    assert p["notes"][0] == "DO NOT POST. This package is for checking only." and "Do not post anything" in p["steps"][-1]
    r = http.get(url + "/download", headers=WA.H_PUB)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store" and r.content == http.get(url + "/download", headers=WA.H_PUB).content
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        assert z.namelist()[:2] == ["1-instructions.txt", "text.txt"] and z.read("text.txt").decode() == words
        assert z.read(p["file"]["name"]) == data and b"DO NOT POST" in z.read("1-instructions.txt")
    for h, code in ((WA.H_CL, 403), (WA.H_T2, 404), ({}, 401)):
        assert http.get(url, headers=h).status_code == code and http.get(url + "/download", headers=h).status_code == code
    env["assets"].data[sha] = b"another file"
    assert http.get(url + "/download", headers=WA.H_PUB).json()["error_code"] == "FILE_UNAVAILABLE"


def test_over_http_this_installation_says_closed_and_refuses(env, http, admin_engine):
    job, _ = item(env, admin_engine)
    st = http.get(f"{WA.W}/jobs/{job}/release", headers=WA.H_PUB).json()
    assert st["open"] is False and st["release"] is None and {r["code"] for r in st["reasons"]} == {"NOT_DEPLOYED", "SWITCHED_OFF"}
    r = http.post(f"{WA.W}/jobs/{job}/release", headers=WA.H_PUB, json={"channel_url": CHANNEL, "reason": "please"})
    assert r.status_code == 409 and r.json()["error_code"] == "MANUAL_RELEASE_CLOSED"
    x, body = uuid.uuid4(), {"asset_sha256": "a" * 64, "content_sha256": "b" * 64, "reason": "why"}
    for step, b in (("review", {**body, **EV}), ("go", {**body, **EV}), ("place", body), ("revoke", {"reason": "why"}),
                    ("not-placed", {"reason": "why"})):
        assert http.post(f"{WA.W}/releases/{x}/{step}", headers=WA.H_PUB, json=b).json()["error_code"] == "MANUAL_RELEASE_CLOSED"
    assert releases(admin_engine) == 0
