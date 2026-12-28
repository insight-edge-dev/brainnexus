"""Shared by the content tests of Mission 45: people with accounts of their own, and finished pieces as a real run leaves them.

Everything exists only in the throwaway database. No provider was asked and nothing is sent; "published" is a row a test wrote.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from contextlib import contextmanager
from dataclasses import replace
from typing import Any

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain.production_b9c import STAGES
from brain_nexus.agents.central_brain.production_script import piece_sha, text_of
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1, T2

A, B2, OTHER, PROP, PROP2 = "brand-m45c", "brand-m45c-two", "brand-m45c-other", "prop-m45c", "prop-m45c-two"
MAKER = ["publisher", "brand_editor"]
SPECS: dict[str, dict[str, Any]] = {
    "maker": {"actor_id": "m45c-maker", "roles": MAKER, "tenant_id": T1, "brand_id": A},
    "editor": {"actor_id": "m45c-editor", "roles": MAKER, "tenant_id": T1, "brand_id": A},
    "mate": {"actor_id": "m45c-mate", "roles": MAKER, "tenant_id": T1, "brand_id": A, "property_id": PROP},  # limited to one property
    "approver": {"actor_id": "m45c-approver", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": A},
    "checker": {"actor_id": "m45c-checker", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": A, "property_id": PROP},  # the same
    "boss": {"actor_id": "m45c-boss", "roles": ["tenant_admin", "sandbox_approver"], "tenant_id": T1},  # no brand of its own
    "partner": {"actor_id": "m45c-partner", "roles": ["brand_editor"], "tenant_id": T1},  # for the whole client, like boss
    "boss_other": {"actor_id": "m45c-boss-other", "roles": ["tenant_admin"], "tenant_id": T2},
    "second": {"actor_id": "m45c-second", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": A},
    "finance": {"actor_id": "m45c-finance", "roles": ["financial_reviewer"], "tenant_id": T1, "brand_id": A},
    "finance_other": {"actor_id": "m45c-finance-other", "roles": ["financial_reviewer"], "tenant_id": T2, "brand_id": OTHER},
    "token": {"actor_id": "m45c-token", "roles": [*MAKER, "sandbox_approver", "tenant_admin"], "tenant_id": T1, "brand_id": A},
    "bot": {"actor_id": "m45c-bot", "roles": MAKER, "tenant_id": T1, "brand_id": A, "human": False},
    "viewer": {"actor_id": "m45c-viewer", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": A},
    "neighbour": {"actor_id": "m45c-neighbour", "roles": [*MAKER, "sandbox_approver", "tenant_admin"], "tenant_id": T1, "brand_id": B2},
    "stranger": {"actor_id": "m45c-stranger", "roles": [*MAKER, "sandbox_approver", "tenant_admin"], "tenant_id": T2, "brand_id": OTHER},
    "padmin": {"actor_id": "m45c-padmin", "roles": ["platform_admin"], "tenant_id": "platform-operator"}}
TOK = {k: secrets.token_urlsafe(32) for k in SPECS}
NO_ACCOUNT = {"m45c-token", "m45c-bot"}  # shared access tokens: no person behind them


class Accounts(DevTokenAuthenticator):
    def authenticate(self, authorization):
        p = super().authenticate(authorization)
        return p if p.actor_id in NO_ACCOUNT else replace(p, user_id=str(uuid.uuid5(uuid.NAMESPACE_DNS, p.actor_id)))


@contextmanager
def app(db, settings, tmp_path_factory):
    from fastapi.testclient import TestClient

    from brain_nexus.app import create_app

    mp = pytest.MonkeyPatch()
    for k in ("BN_PRODUCTION_RUNS_DIR", "BN_MEDIA_STORE_DIR"):
        mp.setenv(k, str(tmp_path_factory.mktemp("m45c")))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    for t, b, pr in ((T1, A, PROP), (T1, A, PROP2), (T1, B2, "prop-m45c-n"), (T2, OTHER, "prop-m45c-o")):
        inprocess.seed_brand(settings, db, tenant_id=t, brand_id=b, property_id=pr)
    table = {TOK[k]: {"brand_id": None, "property_id": None, "human": True, **v} for k, v in SPECS.items()}
    with TestClient(create_app(settings=settings, db=db, authn=Accounts(table))) as c:
        yield c
    mp.undo()


def call(c, who: str, path: str, body: dict | None = None, *, code: int = 200, error: str | None = None, key: str | None = None,
         method: str | None = None, **params) -> Any:
    h = {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": key or uuid.uuid4().hex}
    r = c.request(method or ("GET" if body is None else "POST"), f"/sandbox/v1/{path}", headers=h, params=params, json=body)
    assert r.status_code == code and (error is None or r.json()["error_code"] == error), (path, r.status_code, r.text[:900])
    return r.json() if r.content else None


def words(title: str, *, sources=("k1", "k2"), language="en") -> dict[str, Any]:
    s = {"title": title, "hook": "What comes first?", "key_message": "A calm habit helps.", "language": language, "format": "x",
         "points": [{"heading": "Begin", "text": "Write the limit down.", "sources": [sources[0]]},
                    {"heading": "Go on", "text": "Look at it every week.", "sources": [sources[-1]]}],
         "closing": "Read it again next week.", "notice": "For education only.", "sources": sorted(set(sources)),
         "facts_sha256": {k: hashlib.sha256(k.encode()).hexdigest() for k in sources}}
    return {**s, "sha256": hashlib.sha256(text_of(s).encode()).hexdigest()}


def asset(engine, *, mime: str, brand: str = A, tenant: str = T1, uses=("whatsapp", "youtube"), size=(1080, 1920), ms: int | None = None,
          synthetic: bool = False) -> str:
    sha, aid = hashlib.sha256(uuid.uuid4().bytes).hexdigest(), uuid.uuid4()
    source = "synthetic" if synthetic else "provider_generated"
    prov = {"source": source, "license_status": "SYNTHETIC" if synthetic else "UNKNOWN", "synthetic": synthetic,
            **({} if synthetic else {"provider_id": "openai", "request_id": "req-1"})}
    with engine.begin() as c:
        c.execute(text(
            "INSERT INTO media_assets (asset_id, tenant_id, brand_id, sha256, backend, storage_key, byte_size, mime_type, source,"
            " license_status, synthetic, provenance, rights_status, retention_days, expires_at, registered_by, registered_human, width,"
            " height, duration_ms, created_at) VALUES (:a, :t, :b, :s, 'local', 'k', 4, :m, :src, :lic, :syn, CAST(:p AS jsonb), 'BLOCKED',"
            " 30, now() + interval '30 days', 'm45c', true, :w, :h, :d, now() - interval '1 hour')"),
            {"a": aid, "t": tenant, "b": brand, "s": sha, "m": mime, "src": source, "lic": prov["license_status"], "syn": synthetic,
             "p": json.dumps(prov), "w": size[0], "h": size[1], "d": ms})
        if uses and not synthetic:  # nobody decides about the rights of a stand-in
            clear(c, sha, aid, tenant, brand, uses)
    return sha


def clear(c, sha: str, asset_id: uuid.UUID, tenant: str, brand: str, uses) -> None:
    c.execute(text("INSERT INTO media_rights_decisions (decision_id, asset_id, tenant_id, brand_id, sha256, decision, uses, evidence_ref,"
                   " licensor, reason, decided_by, actor_human) VALUES (:d, :a, :t, :b, :s, 'CLEARED', :u, 'vault:rights/1', 'the client',"
                   " 'own picture', 'm45c-boss', true)"),
              {"d": uuid.uuid4(), "a": asset_id, "t": tenant, "b": brand, "s": sha, "u": list(uses)})


def finished(engine, title: str = "Position size in three steps", *, pipeline: str = "static", brand: str = A, prop: str | None = PROP,
             tenant: str = T1, script: dict | None = None, real: bool = True, verdicts: dict | None = None, holds=(), missing=(),
             uses=("whatsapp", "youtube"), topic: str | None = None, maker: str = "m45c-maker", draft=(), compliance="PASS", voice: bool = False) -> dict[str, Any]:
    """A piece that waits for its approval. ``real=False``: a practice run without words of its own."""
    s = (script or words(title)) if real else None
    video = pipeline in ("shorts", "longform")
    main = asset(engine, brand=brand, tenant=tenant, uses=uses, synthetic=not real, mime="video/mp4" if video else "image/png",
                 size=(1920, 1080) if pipeline == "longform" else (1080, 1920), ms=40_000 if video else None)
    cover = asset(engine, brand=brand, tenant=tenant, uses=uses, synthetic=not real, mime="image/png") if video else None
    eid, aid = uuid.uuid4(), uuid.uuid4()
    sha = piece_sha(s["sha256"], [main]) if s else hashlib.sha256(eid.bytes).hexdigest()
    media = [{"asset_sha256": main, "mime_type": "video/mp4" if video else "image/png", "role": "video" if video else "static_creative", "synthetic": not real},
             *([{"asset_sha256": cover, "mime_type": "image/png", "role": "thumbnail_9x16", "synthetic": not real}] if cover else []),
             *([{"asset_sha256": asset(engine, brand=brand, tenant=tenant, uses=uses, synthetic=not real, mime="audio/wav", ms=40_000),
                 "mime_type": "audio/wav", "role": "voiceover", "synthetic": not real}] if voice else [])]
    evidence = {"evidence_matching": {"report_sha256": hashlib.sha256(sha.encode()).hexdigest(), "verdicts": verdicts or {"SUPPORTED": 3},
                                      "claims": [{"claim_id": "c1", "verdict": "SUPPORTED", "sources": ["k1"]}]},
                "video_composition": {"design": {"main_sha256": [main], "holds": list(holds), "media_origin": "REAL_AI_GENERATED" if real else "TEST_FIXTURE"}}}
    stages = [{"index": i, "key": k, "name": n, "status": compliance if k == "compliance" else "PASS" if i < 16 else "WAITING" if i == 16 else "PENDING",
               "evidence": evidence.get(k), "media": media if k == "video_composition" else [],
               "provenance": {"kind": "real" if real else "deterministic"} if k == "script_generation" else None} for i, k, n in STAGES]
    result = {"run_status": "AWAITING_APPROVAL", "waiting_for": {"stage": "approval"}, "stages": stages,
              "state": {"approval_id": str(aid), "payload_sha256": sha, "title": title, "draft_wording": list(draft), "channel": f"{brand}-channel",
                        "package": {"complete": not missing, "missing": list(missing), "failing": [], "files": []}, **({"script": s} if s else {})}}
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256, author_id, risk_class, level,"
                       " decision, source, synthetic) VALUES (:a, :t, :b, :p, :s, :h, 'agent:A15', 'standard', 'sandbox_review', 'PENDING',"
                       " 'SYNTHETIC', true)"), {"a": aid, "t": tenant, "b": brand, "p": prop, "s": f"brain:{eid}:{title}"[:200], "h": sha})
        c.execute(text(
            "INSERT INTO brain_executions (execution_id, tenant_id, brand_id, property_id, actor_id, correlation_id, idempotency_key,"
            " request_sha256, temporal_workflow_id, spec_workflow_id, status, objective, result) VALUES (:e, :t, :b, :p, :m, 'c', :k, :h, :k,"
            " 'W12', 'RUNNING', CAST(:o AS jsonb), CAST(:r AS jsonb))"),
            {"e": eid, "t": tenant, "b": brand, "p": prop, "m": maker, "k": f"m45c-{eid}", "h": "0" * 64,
             "o": json.dumps({"kind": "production_run_b9c", "pipeline": pipeline, "topic": topic or title, "language": (s or {}).get("language", "en")}),
             "r": json.dumps(result)})
    return {"id": f"pr-{eid}", "run": eid, "approval": str(aid), "asset": sha, "main": main, "cover": cover, "script": s}


def approved_news(engine, *, brand: str = A, tenant: str = T1, mark: str = "m45c") -> str:
    """The run of an observation that a second person approved; an update names it in ``from_signal``."""
    eid, aid = uuid.uuid4(), uuid.uuid4()
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("INSERT INTO approvals (approval_id, tenant_id, brand_id, subject_ref, asset_sha256, author_id, approver_id, approver_role, approver_human,"
                       " approver_kind, risk_class, level, decision, source, synthetic) VALUES (:a, :t, :b, :s, :h, 'agent:A06', :w, 'sandbox_approver', true,"
                       " 'SANDBOX_SYNTHETIC', 'standard', 'sandbox_review', 'GO', 'SYNTHETIC', true)"),
                  {"a": aid, "t": tenant, "b": brand, "s": f"brain:{eid}:news", "h": "1" * 64, "w": f"{mark}-approver"})
        c.execute(text("INSERT INTO brain_executions (execution_id, tenant_id, brand_id, actor_id, correlation_id, idempotency_key, request_sha256,"
                       " temporal_workflow_id, spec_workflow_id, status, objective, result, approval_id) VALUES (:e, :t, :b, 'agent:run', 'c', :k, :h, :k, 'W03',"
                       " 'AWAITING_APPROVAL', '{}', '{}', :a)"), {"e": eid, "t": tenant, "b": brand, "k": f"{mark}-{eid}", "h": "0" * 64, "a": aid})
    return str(eid)


def change(engine, piece: dict[str, Any], **state) -> None:
    """The stored run says something else now: what a mistake, a bug or somebody at the database could do."""
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE brain_executions SET result = jsonb_set(result, '{state}', result->'state' || CAST(:s AS jsonb)) WHERE execution_id = :e"),
                  {"s": json.dumps(state), "e": piece["run"]})


def approve(c, who: str, piece: dict[str, Any], *, code: int = 200, error: str | None = None, publication: bool = True, **kw) -> Any:
    item = call(c, who, f"content/items/{piece['id']}")
    return call(c, who, f"content/items/{piece['id']}/approve", {
        "asset_hash": item["actions"]["asset_hash"], "content_version": item["actions"]["content_version"],
        "expected_version": item["actions"]["expected_version"], "for_publication": publication, **kw}, code=code, error=error)


def job(engine, piece: dict[str, Any], *, state: str = "PUBLISHED", platform: str = "youtube", ref: str | None = "dQw4w9WgXcQ", synthetic: bool = False,
        receipt: dict | None = None, brand: str = A, approval: str | None = None, prop: str | None = PROP, asset_sha: str | None = None) -> str:
    """A publication job as the engine leaves it."""
    from brain_nexus.tests import test_m39_wa_api as WA

    account = WA._wa_account(engine, f"m45c-{uuid.uuid4().hex[:8]}", brand=brand, prop=prop)
    jid = uuid.uuid4()
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text(
            "INSERT INTO publication_jobs (job_id, tenant_id, brand_id, property_id, platform, account_id, idempotency_key, billable_key,"
            " request_sha256, asset_sha256, content_version, format, content, approval_id, state, attempts, max_attempts, platform_ref, receipt,"
            " automated, synthetic, created_by) VALUES (:j, :t, :b, :p, :pl, :a, :k, :h, :h, coalesce(:s2, (SELECT asset_sha256 FROM approvals WHERE approval_id = :ap)), 1, 'x', '{}', :ap, :s, 1, 3, :ref,"
            " CAST(:rc AS jsonb), false, :syn, 'm45c-maker')"),
            {"j": jid, "t": T1, "b": brand, "p": prop, "pl": platform, "a": account, "k": f"k-{jid}", "h": hashlib.sha256(jid.bytes).hexdigest(),
             "ap": approval or piece["approval"], "s": state, "s2": asset_sha, "ref": ref if state == "PUBLISHED" else None, "syn": synthetic,
             "rc": json.dumps(receipt or {"verified": "OK"}) if state == "PUBLISHED" else None})
    return str(jid)


def wipe(engine) -> None:
    from brain_nexus.tests.m44_support import drop_m44_rows

    drop_m44_rows(engine)
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("publication_job_events", "publication_jobs"):
            c.execute(text(f"DELETE FROM {t} WHERE brand_id = ANY(:b)"), {"b": [A, B2, OTHER]})
        gone = "FROM approvals WHERE brand_id = ANY(:b) AND (subject_ref LIKE 'brain:%' OR subject_ref LIKE 'native:%')"
        # with what hangs on them: a signature without its approval makes a copy of this database impossible to restore (test_m45_after_restore)
        c.execute(text(f"DELETE FROM approval_signoffs WHERE approval_id IN (SELECT approval_id {gone})"), {"b": [A, B2, OTHER]})
        c.execute(text(f"DELETE {gone}"), {"b": [A, B2, OTHER]})
