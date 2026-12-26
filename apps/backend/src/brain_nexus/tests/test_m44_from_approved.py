"""From an approved piece to its WhatsApp job (Mission 44, PROPOSED): exactly the approved words and file, or a refusal.

The pieces have the shape of a real production run (own script, one finished file, an approval for publication) and exist only
in the throwaway database. No provider was asked and nothing is sent.
"""

from __future__ import annotations

import hashlib
import io
import json
import uuid
import zipfile

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain.production_script import piece_sha, text_of
from brain_nexus.core.content_items import ContentCenter
from brain_nexus.core.contracts import Scope
from brain_nexus.publishing.engine.service import EngineError
from brain_nexus.publishing.whatsapp import from_approved as FA
from brain_nexus.tests import test_m39_wa_api as WA
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m44_manual_release import clean, env, http, who  # noqa: F401 (fixtures)

B, PROP = R.B, R.PROP
CLOSED_OTHER = "brand-m44from-other"


def script() -> dict:
    s = {"title": f"One idea {uuid.uuid4().hex[:6]}", "hook": "What comes first?", "key_message": "A calm habit – ₹0, ✓.",
         "points": [{"heading": "Begin", "text": "Write it down.", "sources": ["k1"]}], "closing": "Read it again.",
         "notice": "For education only."}
    return {**s, "sha256": hashlib.sha256(text_of(s).encode()).hexdigest()}


def piece(env, admin_engine, *, kind="HUMAN_PUBLICATION", decision="GO", files=1, synthetic=False, source="provider_generated",
          words_kind="real", approved_sha=None, account_brand=B, cleared=True, mime="image/png", with_script=True, late=False,
          data=None, also=(), state=None):
    """(approval id, channel, script, file bytes) of a finished production run."""
    s = script() if with_script else None
    aid, eid, made = uuid.uuid4(), uuid.uuid4(), []
    for _ in range(files):
        one = data or b"\x89PNG " + uuid.uuid4().bytes
        R._file(admin_engine, synthetic=synthetic, source=source, cleared=cleared, sha=env["assets"].add(one), mime=mime,
                prov={"provider_id": "openai", "request_id": "req-1"} if source == "provider_generated" else {})
        made.append(one)
    shas = [hashlib.sha256(d).hexdigest() for d in made]
    sha = approved_sha or (piece_sha(s["sha256"], shas) if s else "1" * 64)
    account = WA._wa_account(admin_engine, f"m44from-{uuid.uuid4().hex[:8]}", brand=account_brand, prop=PROP if account_brand == B else None)
    result = {"state": {"approval_id": str(aid), "payload_sha256": sha, "draft_wording": [], **({"script": s} if s else {}), **(state or {})},
              "stages": [{"index": 6, "key": "script_generation", "status": "PASS", "provenance": {"kind": words_kind}},
                         {"index": 14, "key": "video_composition", "status": "PASS",
                          "evidence": {"design": {"main_sha256": shas, "media_origin": "REAL_AI_GENERATED"}},
                          "media": [{"asset_sha256": x, "synthetic": synthetic} for x in [*shas, *also]]}]}
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256, author_id,"
            " approver_id, approver_role, approver_human, approver_kind, risk_class, level, decision, source, synthetic) VALUES"
            " (:a, :t, :b, :p, :s, :h, 'agent:A15', 'm44rel-approver', 'sandbox_approver', true, :k, 'standard',"
            " 'sandbox_review', :d, 'SYNTHETIC', true)"),
            {"a": aid, "t": T1, "b": B, "p": PROP, "s": f"brain:{eid}:note", "h": sha, "k": kind, "d": decision})
        if decision == "GO":
            c.execute(text(
                "INSERT INTO approval_signoffs (signoff_id, tenant_id, brand_id, approval_id, approver_actor_id, approver_user_id,"
                " human_key, approver_human, roles, capacity, decision, asset_sha256, content_version, policy, created_at,"
                " expires_at) VALUES (:i, :t, :b, :a, 'm44rel-approver', :u, :k, true, '{sandbox_approver}', 'content', 'approve',"
                " :h, 1, 'single_independent', now() - make_interval(hours => :ago), now() + interval '1 day')"),
                {"i": uuid.uuid4(), "t": T1, "b": B, "a": aid, "u": R.USERS["approver"], "k": f"user:{R.USERS['approver']}",
                 "h": sha, "ago": 1 if late else 0})
        c.execute(text(
            "INSERT INTO brain_executions (execution_id, tenant_id, brand_id, property_id, actor_id, correlation_id,"
            " idempotency_key, request_sha256, temporal_workflow_id, spec_workflow_id, status, objective, result) VALUES (:e, :t,"
            " :b, :p, 'agent:run', 'c', :k, :h, :k, 'W12', 'RUNNING', '{\"kind\": \"production_run_b9c\"}', CAST(:r AS jsonb))"),
            {"e": eid, "t": T1, "b": B, "p": PROP, "k": f"m44from-{eid}", "h": "0" * 64, "r": json.dumps(result)})
        # the simulated draft the run was opened with: its practice answers are no part of the piece
        c.execute(text(
            "INSERT INTO brain_executions (execution_id, tenant_id, brand_id, property_id, actor_id, correlation_id,"
            " idempotency_key, request_sha256, temporal_workflow_id, spec_workflow_id, status, objective, result, approval_id)"
            " VALUES (:e, :t, :b, :p, 'agent:run', 'c', :k, :h, :k, 'W12', 'AWAITING_APPROVAL', '{}', CAST(:r AS jsonb), :a)"),
            {"e": uuid.uuid4(), "t": T1, "b": B, "p": PROP, "k": f"m44from-draft-{eid}", "h": "0" * 64, "a": aid,
             "r": json.dumps({"payload": "sample words", "steps": [{"provenance": {"answer_source": "mock"}}]})})
    return str(aid), account, s, made


def plan(env, aid, account, name="publisher", key=None, **kw):
    return FA.plan(env["s"].engine, who(name, **kw), approval_id=aid, account_id=account, idempotency_key=key or f"k-{uuid.uuid4()}")


def refused(env, code, aid, account, *a, **kw):
    with pytest.raises(EngineError) as e:
        plan(env, aid, account, *a, **kw)
    assert e.value.code == code, (e.value.code, e.value.message)
    assert e.value.message[0].isupper() and e.value.message.endswith(".")  # a plain sentence for the person
    return e.value


def jobs(admin_engine) -> int:
    with admin_engine.connect() as c:
        return c.execute(text("SELECT count(*) FROM publication_jobs WHERE brand_id=:b"), {"b": B}).scalar_one()


def test_the_job_and_its_package_carry_exactly_the_approved_words_and_file(env, http, admin_engine):  # noqa: F811
    aid, account, s, (data,) = piece(env, admin_engine)
    made, job = plan(env, aid, account, key="k-same-key-1")
    approved = piece_sha(s["sha256"], [hashlib.sha256(data).hexdigest()])  # one hash over the words and the file
    assert made and job["state"] == "PENDING" and job["asset_sha256"] == approved and job["approval_id"] == aid
    again, same = plan(env, aid, account, key="k-same-key-1")
    assert not again and same["job_id"] == job["job_id"]  # a repeated click is the same job
    p = http.get(f"{WA.W}/jobs/{job['job_id']}/package", headers=WA.H_PUB).json()
    assert p["text"].encode() == text_of(s).encode() and p["text_sha256"] == s["sha256"]
    assert p["file"]["sha256"] == hashlib.sha256(data).hexdigest() and p["may_post"] is False
    z = zipfile.ZipFile(io.BytesIO(http.get(f"{WA.W}/jobs/{job['job_id']}/package/download", headers=WA.H_PUB).content))
    assert z.read("text.txt") == text_of(s).encode() and z.read(p["file"]["name"]) == data


def test_the_engine_never_uses_the_job_for_a_rehearsal(env, admin_engine):  # noqa: F811
    aid, account, *_ = piece(env, admin_engine)
    job = plan(env, aid, account)[1]["job_id"]
    got = env["s"].engine.execute(who("publisher"), job)
    assert (got["state"], got["last_code"], got["attempts"], got["receipt"]) == ("HELD", "WAITS_FOR_RELEASE", 0, None)


def test_a_release_accepts_the_job_and_stays_bound_to_words_and_file(env, admin_engine):  # noqa: F811
    aid, account, *_ = piece(env, admin_engine)
    job = plan(env, aid, account)[1]["job_id"]
    closed = R.MR.ManualRelease(env["s"].engine, env["s"].whatsapp_adapter, environ={})  # the shipped state
    R.refused(closed.request, "MANUAL_RELEASE_CLOSED", who("publisher"), job, channel_url=R.CHANNEL, reason="why")
    R.upto(env, job, "PLACED")
    for change in ({"text": "Other words"}, {"media_sha256": "2" * 64}):
        aid, account, *_ = piece(env, admin_engine)
        job = plan(env, aid, account)[1]["job_id"]
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("UPDATE publication_jobs SET content = content || CAST(:c AS jsonb) WHERE job_id=:j"),
                      {"c": json.dumps(change), "j": job})
        R.refused(env["rel"].request, "CONTENT_CHANGED", who("publisher"), job, channel_url=R.CHANNEL, reason="why")


def test_a_file_without_rights_is_stopped_by_the_release(env, admin_engine):  # noqa: F811
    aid, account, *_ = piece(env, admin_engine, cleared=False)
    job = plan(env, aid, account)[1]["job_id"]
    R.refused(env["rel"].request, "RIGHTS_NOT_CLEARED", who("publisher"), job, channel_url=R.CHANNEL, reason="why")


@pytest.mark.parametrize(("make", "code"), [
    ({"kind": "SANDBOX_SYNTHETIC"}, "REHEARSAL_APPROVAL"),
    ({"decision": "PENDING"}, "APPROVAL_NOT_GO"),
    ({"decision": "REJECTED"}, "APPROVAL_NOT_GO"),
    ({"synthetic": True, "source": "synthetic", "cleared": False}, "TEST_FIXTURE_NOT_PUBLISHABLE"),
    ({"approved_sha": "9" * 64}, "OTHER_WORDS"),
    ({"words_kind": "deterministic"}, "SAMPLE_WORDS"),
    ({"with_script": False}, "SAMPLE_WORDS"),
    ({"files": 0}, "ORIGIN_NOT_RECORDED"),  # a run that lost its files is not a text-only piece
    ({"files": 2, "mime": "video/mp4"}, "FILES_NOT_A_CAROUSEL"),
    ({"files": 21}, "FILES_NOT_A_CAROUSEL"),
    ({"mime": "application/pdf"}, "FILE_TYPE_NOT_SUPPORTED"),
    ({"late": True}, "NOT_APPROVED_FOR_PUBLICATION"),
    ({"mime": "text/vtt"}, "FILE_TYPE_NOT_SUPPORTED"),
])
def test_what_is_not_exactly_approved_for_publication_is_refused(env, admin_engine, make, code):  # noqa: F811
    aid, account, *_ = piece(env, admin_engine, **make)
    before = jobs(admin_engine)
    refused(env, code, aid, account)
    assert jobs(admin_engine) == before


def test_an_internal_test_client_is_refused(env, admin_engine):  # noqa: F811
    aid, account, *_ = piece(env, admin_engine)
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO internal_test_clients (tenant_id, marked_by) VALUES (:t, 'test')"), {"t": T1})
    refused(env, "DEVELOPMENT_TEST_OUTPUT", aid, account)


def test_a_suspended_client_is_refused(env, admin_engine):  # noqa: F811
    aid, account, *_ = piece(env, admin_engine)
    with admin_engine.begin() as c:
        was = c.execute(text("SELECT status FROM tenants WHERE tenant_id=:t"), {"t": T1}).scalar_one()
        c.execute(text("UPDATE tenants SET status='suspended' WHERE tenant_id=:t"), {"t": T1})
    try:
        refused(env, "CLIENT_SUSPENDED", aid, account)
    finally:
        with admin_engine.begin() as c:
            c.execute(text("UPDATE tenants SET status=:s WHERE tenant_id=:t"), {"s": was, "t": T1})


def test_another_brand_channel_or_client_is_refused(env, admin_engine):  # noqa: F811
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand M44 from (tests)') ON CONFLICT DO NOTHING"), {"b": CLOSED_OTHER, "t": T1})
    aid, _, *_ = piece(env, admin_engine)
    _, foreign, *_ = piece(env, admin_engine, account_brand=CLOSED_OTHER)
    refused(env, "WRONG_CHANNEL", aid, foreign)
    refused(env, "WRONG_CHANNEL", aid, "no-such-channel")
    aid, account, *_ = piece(env, admin_engine)
    refused(env, "APPROVAL_NOT_FOUND", aid, account, scope=Scope(tenant_id=T1, brand_id=CLOSED_OTHER, property_id=None))
    refused(env, "APPROVAL_NOT_FOUND", aid, account, scope=Scope(tenant_id=R.OTHER, brand_id=None, property_id=None))
    refused(env, "APPROVAL_NOT_FOUND", str(uuid.uuid4()), account)
    with admin_engine.begin() as c:
        c.execute(text("UPDATE social_accounts SET status='suspended' WHERE account_id=:a"), {"a": account})
    refused(env, "CHANNEL_NOT_IN_USE", aid, account)


def test_only_a_signed_in_publisher_makes_the_job(env, http, admin_engine):  # noqa: F811
    aid, account, *_ = piece(env, admin_engine)
    refused(env, "PUBLISHER_REQUIRED", aid, account, "approver")
    refused(env, "SIGNED_IN_PERSON_REQUIRED", aid, account, human=False)
    refused(env, "SIGNED_IN_PERSON_REQUIRED", aid, account, user_id=None)
    r = http.post(f"{WA.W}/jobs/from-approval", json={"approval_id": aid, "account_id": account},
                  headers={**WA.H_PUB, "Idempotency-Key": uuid.uuid4().hex})
    assert (r.status_code, r.json()["error_code"]) == (403, "SIGNED_IN_PERSON_REQUIRED")  # a shared access token is no person


def test_the_same_piece_has_one_job_per_channel_until_it_ends_without_a_post(env, admin_engine):  # noqa: F811
    aid, account, *_ = piece(env, admin_engine)
    first = plan(env, aid, account)[1]["job_id"]
    assert refused(env, "DUPLICATE_PUBLICATION", aid, account).details == {"job_id": first}
    second = WA._wa_account(admin_engine, f"m44from-{uuid.uuid4().hex[:8]}", brand=B, prop=PROP)
    assert plan(env, aid, second)[0]  # another channel of the brand is another post
    env["s"].engine.cancel(who("publisher"), first, "planned by mistake")
    assert plan(env, aid, account)[1]["job_id"] != first
    refused(env, "DUPLICATE_PUBLICATION", aid, account)


def test_the_item_page_shows_the_words_that_are_approved(db, settings):
    s = script()
    with db.scoped(T1) as c:
        eid = str(c.execute(text("SELECT execution_id FROM brain_executions WHERE tenant_id=:t LIMIT 1"), {"t": T1}).scalar_one())
    got = ContentCenter(db, settings)._script(T1, {"run": {"execution_id": eid}, "script": s})
    assert (got["text"], got["payload_sha256"], got["caption"], got["synthetic"]) == (text_of(s), s["sha256"], None, False)
