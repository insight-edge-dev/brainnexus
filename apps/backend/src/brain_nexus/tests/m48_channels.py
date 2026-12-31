"""Shared by the Mission 48 tests of Telegram and Facebook: the rules of a server, and a rehearsal without one, both with the stand-ins of the two platforms.

On the "server" the requests go through ``GuardedTransport`` as they would on a real one; at its end stands the stand-in in memory. The build, the people
and the records are made up in the throwaway database. Nothing reaches Telegram or Facebook.
"""

from __future__ import annotations

import hashlib
import json
import random
import struct
import uuid
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain.production_script import piece_sha, text_of
from brain_nexus.core.clients import ClientError
from brain_nexus.publishing import routine_verdict
from brain_nexus.publishing.engine.factory import build_services
from brain_nexus.publishing.engine.service import EngineError
from brain_nexus.publishing.facebook import api as facebook_api
from brain_nexus.publishing.facebook.stand_in import FacebookStandIn
from brain_nexus.publishing.platforms import channel_posts
from brain_nexus.publishing.platforms.channel_store import ChannelError
from brain_nexus.publishing.platforms.channel_transport import (
    GuardedTransport,
    load_channel_config,
)
from brain_nexus.publishing.release_platforms import ReleaseError
from brain_nexus.publishing.telegram import api as telegram_api
from brain_nexus.publishing.telegram.stand_in import TelegramStandIn
from brain_nexus.publishing.youtube.config import load_youtube_config
from brain_nexus.publishing.youtube.mock_transport import MockGoogleTransport
from brain_nexus.tests import test_m39_wa_api as WA
from brain_nexus.tests import test_m44_from_approved as F
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.m44_support import CHANNELS, UPLOADS, cleared_build
from brain_nexus.tests.test_m39_yt_api import CFG, _account
from brain_nexus.workflows.publication import machine_principal

SWITCHES = [f"BN_{p}_{what}_ENABLED" for p in ("TELEGRAM", "FACEBOOK") for what in ("CONNECT", "PUBLISH")]
BACK = "https://app.example.test/oauth/facebook"
APP = ("1000000000000001", "made-up-app-secret")
SERVER = {"BN_ENV": "staging", **dict.fromkeys(SWITCHES, "1"), "BN_FACEBOOK_REDIRECT_URIS": BACK, "META_APP_ID": APP[0], "META_APP_SECRET": APP[1]}
PLATFORMS = ("telegram", "facebook")
W = machine_principal(T1, R.B)
KEY = "7000000001:AAmade_up_key_for_the_tests_only_00001"
SOUNDS = ("ka", "lo", "mi", "ne", "ru", "sa", "to", "vi", "be", "du", "fa", "go", "hi", "ju", "pe", "zo")
FIRST = {"telegram": "public", "facebook": "private"}
who = R.who


def allowed(_key: str, _act: str) -> None:
    """The approved record of the connector says yes; ``test_m46_connector_records`` and the tests of the transport ask for the real one."""
    return


def way(platform: str, stand_in: Any, *, uploads: bool, environ: dict[str, str] | None = None, record: Any = allowed) -> tuple[Any, GuardedTransport]:
    env = SERVER if environ is None else environ
    label, act = {"telegram": ("Telegram", telegram_api.act), "facebook": ("Facebook", facebook_api.act)}[platform]
    cfg = load_channel_config(platform, env.get)
    return cfg, GuardedTransport(cfg, label, act, environ=env, send=stand_in.request, record=record, uploads_flag=uploads)


def on_a_server(db, settings, assets, standins: dict[str, Any], *, uploads: bool, environ: dict[str, str] | None = None):
    s = build_services(db, replace(settings, env="staging"), assets=assets, config=load_youtube_config(CFG.get), transport=MockGoogleTransport(),
                       channels={p: way(p, x, uploads=uploads, environ=environ) for p, x in standins.items()})
    s.live.environ = s.release.environ = SERVER if environ is None else environ
    s.live.routine = yes
    return s


def rehearsal(db, settings, assets, standins: dict[str, Any]):
    return build_services(db, replace(settings, env="staging"), assets=assets, config=load_youtube_config(CFG.get), transport=MockGoogleTransport(),
                          channels={p: (load_channel_config(p, {}.get), x) for p, x in standins.items()})


def yes(conn, *, asset_sha256, now, **_) -> routine_verdict.Verdict:
    return routine_verdict.Verdict(True, "PASSED", "verdict-for-tests", asset_sha256, now + timedelta(hours=1))


def sql(admin_engine, q: str, **a):
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        r = c.execute(text(q), a)
        return [dict(x) for x in r.mappings().all()] if r.returns_rows else r.rowcount


@contextmanager
def world(db, settings, admin_engine):
    """One client brand with a cleared place on both platforms, opened for the installation by the owner as on the page Platforms."""
    standins, assets = {"telegram": TelegramStandIn(), "facebook": FacebookStandIn()}, WA.DictAssets()
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants VALUES (:t, 'Another client') ON CONFLICT DO NOTHING"), {"t": R.OTHER})
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand M44 release (tests)') ON CONFLICT DO NOTHING"), {"b": R.B, "t": T1})
        for p, risk in ((R.PROP, "STANDARD"), (R.PROP_REG, "REGULATED")):
            c.execute(text("INSERT INTO properties VALUES (:p, :t, :b, :p, :r) ON CONFLICT DO NOTHING"), {"p": p, "t": T1, "b": R.B, "r": risk})
    category = uuid.uuid4()
    sql(admin_engine, "INSERT INTO taxonomy_nodes (node_id, tenant_id, level, slug, name, created_by, updated_by) VALUES (:n, 'platform-operator', 'industry', :s, :s,"
        " 'test', 'test')", n=category, s=f"m48-{str(category)[:8]}")
    sql(admin_engine, "INSERT INTO brand_niche_selections (tenant_id, brand_id, node_id, is_primary, selected_by) VALUES (:t, :b, :n, true, 'test')", t=T1, b=R.B, n=category)
    with cleared_build(admin_engine, T1, R.B, [(R.PROP, x) for x in PLATFORMS]), opened(admin_engine):
        yield {"db": db, "assets": assets, **standins, "s": on_a_server(db, settings, assets, standins, uploads=True),
               "api": on_a_server(db, settings, assets, standins, uploads=False), "rehearsal": rehearsal(db, settings, assets, standins)}
    sql(admin_engine, "DELETE FROM brand_niche_selections WHERE brand_id=:b", b=R.B)
    sql(admin_engine, "DELETE FROM taxonomy_nodes WHERE node_id=:n", n=category)


@contextmanager
def opened(admin_engine):
    """The Super Admin opened the two platforms for this installation."""
    sql(admin_engine, "INSERT INTO platform_switches (tenant_id, level, platform, version, open, reason, set_by) SELECT 'platform-operator', 'installation', p, 1, true,"
        " 'only for tests', 'test-owner' FROM unnest(CAST(:p AS text[])) p", p=list(PLATFORMS))
    try:
        yield
    finally:
        sql(admin_engine, "DELETE FROM platform_switches WHERE set_by='test-owner'")


def forget(admin_engine) -> None:
    """These records cannot be deleted by design; other files of the run count real rows."""
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for t in (*UPLOADS, "manual_release_decisions", "manual_releases"):
            c.execute(text(f"DELETE FROM {t}"))
        for t in ("publish_records", "publication_job_events", "publication_jobs", *CHANNELS):
            c.execute(text(f"DELETE FROM {t} WHERE brand_id=:b"), {"b": R.B})
        c.execute(text("DELETE FROM automation_schedules WHERE brand_id=:b"), {"b": R.B})
        c.execute(text("DELETE FROM platform_token_vault WHERE brand_id=:b AND ref LIKE ANY(ARRAY['%/telegram/%', '%/facebook/%'])"), {"b": R.B})


def stage(admin_engine, state: str, platform: str) -> None:
    """The record of the place: ``canary`` or ``passed``, for the installed build, in force. The installation has one trial at a time."""
    assert sql(admin_engine, "UPDATE release_records SET state=:s, created_at=now(), ended_at=CASE WHEN :s='passed' THEN now() END, expires_at=now() + interval '2 days'"
               " WHERE scope_brand=:b AND scope_property=:p AND platform=:pl", s=state, b=R.B, p=R.PROP, pl=platform)


def account(admin_engine, platform: str, *, handle: str | None = None, prop: str | None = R.PROP, tenant: str = T1, brand: str = R.B) -> str:
    return _account(admin_engine, f"m48-{platform[:2]}-{uuid.uuid4().hex[:8]}", platform=platform, tenant=tenant, brand=brand, prop=prop, handle=handle or f"Our channel {uuid.uuid4().hex[:6]}")


def key(n: int | None = None) -> str:
    """The key of a bot of its own."""
    n = n or 7_000_000_000 + uuid.uuid4().int % 900_000_000
    return f"{n}:AAmade_up_key_for_the_tests_only_{n % 100000:05d}"


def code(fn, *a, **kw) -> str:
    with pytest.raises((EngineError, ClientError, ReleaseError, ChannelError)) as e:
        fn(*a, **kw)
    return e.value.code


def words() -> str:
    return f"A quiet habit: write one line a day. {uuid.uuid4().hex[:10]}"


def script() -> dict[str, Any]:
    """Words of its own for every piece: a post that says nearly the same as an earlier one is stopped (``near_repeat``)."""
    some = lambda n: " ".join(f"{random.choice(SOUNDS)}{random.choice(SOUNDS)}{random.choice(SOUNDS)}" for _ in range(n))
    s = {"title": f"One idea {some(3)}", "hook": f"What comes first? {some(6)}", "key_message": f"A calm habit – ₹0, ✓. {some(9)}",
         "points": [{"heading": some(2), "text": some(12), "sources": ["k1"]}], "closing": some(8), "notice": "For education only."}
    return {**s, "sha256": hashlib.sha256(text_of(s).encode()).hexdigest()}


def made(env, admin_engine, platform: str, *, data: bytes | None = None, mime: str = "image/png", files: int = 1, cleared: bool = True, **kw) -> tuple[str, dict[str, Any]]:
    """(approval id, script) of an approved piece whose files are cleared for this platform."""
    with patch.object(F, "script", script):
        aid, _, s, blobs = F.piece(env, admin_engine, files=files, mime=mime, data=data, cleared=False, **kw)
    if cleared:
        for b in blobs:
            sql(admin_engine, "INSERT INTO media_rights_decisions (decision_id, asset_id, tenant_id, brand_id, sha256, decision, uses, evidence_ref, licensor, reason, decided_by,"
                " actor_human) SELECT gen_random_uuid(), asset_id, tenant_id, brand_id, sha256, 'CLEARED', ARRAY[CAST(:p AS text)], 'vault:rights/3', 'the client', 'own',"
                " 'm44rel-approver', true FROM media_assets WHERE tenant_id=:t AND brand_id=:b AND sha256=:s", p=platform, t=T1, b=R.B, s=hashlib.sha256(b).hexdigest())
    return aid, s


def decided(platform: str, *, visibility: str | None = None, **kw) -> dict[str, Any]:
    return {"paid_promotion": False, **({"privacy_status": visibility or "private"} if platform == "facebook" else {}), **kw}


def planned(env, admin_engine, platform: str, account_id: str, *, at: datetime | None = None, visibility: str | None = None, synthetic_media: bool | None = None, **kw) -> str:
    aid, _ = made(env, admin_engine, platform, **{"data": png(), **kw})
    said = decided(platform, visibility=visibility, **({"contains_synthetic_media": synthetic_media} if synthetic_media is not None else {}))
    return channel_posts.plan(env["api"].engine, who("publisher"), platform, approval_id=aid, account_id=account_id, idempotency_key=f"k-{uuid.uuid4()}", decisions=said,
                              not_before=at)[1]["job_id"]


def album(env, admin_engine, platform: str, account_id: str, pictures: list[bytes], **kw) -> str:
    """A job for one approved piece with several pictures, each with bytes of its own."""
    aid, s = made(env, admin_engine, platform, data=pictures[0], mime="image/jpeg")
    for b in pictures[1:]:
        made(env, admin_engine, platform, data=b, mime="image/jpeg")  # puts the file with its rights into the library
    shas = [hashlib.sha256(b).hexdigest() for b in pictures]
    sha = piece_sha(s["sha256"], shas)
    for t in ("approvals", "approval_signoffs"):
        sql(admin_engine, f"UPDATE {t} SET asset_sha256=:s WHERE approval_id=CAST(:a AS uuid)", s=sha, a=aid)
    sql(admin_engine, "UPDATE approval_signoffs SET created_at=now() WHERE approval_id=CAST(:a AS uuid)", a=aid)  # decided when all the files were there
    stages = [{"index": 6, "key": "script_generation", "status": "PASS", "provenance": {"kind": "real"}},
              {"index": 14, "key": "video_composition", "status": "PASS", "evidence": {"design": {"main_sha256": shas, "media_origin": "REAL_AI_GENERATED"}},
               "media": [{"asset_sha256": x, "synthetic": False} for x in shas]}]
    sql(admin_engine, "UPDATE brain_executions SET result = jsonb_set(jsonb_set(result, '{stages}', CAST(:g AS jsonb)), '{state,payload_sha256}', CAST(:s AS jsonb)) WHERE"
        " result->'state'->>'approval_id' = :a AND objective->>'kind'='production_run_b9c'", g=json.dumps(stages), s=json.dumps(sha), a=aid)
    return channel_posts.plan(env["api"].engine, who("publisher"), platform, approval_id=aid, account_id=account_id, idempotency_key=f"k-{uuid.uuid4()}",
                              decisions=decided(platform, **kw))[1]["job_id"]


def png(w: int = 1080, h: int = 1080) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII5B", 13, b"IHDR", w, h, 8, 2, 0, 0, 0) + uuid.uuid4().bytes * 4


def released(env, job: str, state: str = "GO") -> str:
    rel, seen = env["api"].release, R.shown(env["api"].release, job)
    rid = rel.request(who("publisher"), job, reason="posted by the application", way="application")["release_id"]
    if state in ("REVIEWED", "GO"):
        rel.review(who("reviewer"), rid, **seen, **R.EV, reason="reviewed")
    if state == "GO":
        rel.go(who("go"), rid, **seen, **R.EV, reason="GO for one post")
    return rid


def job_of(env, job: str) -> dict[str, Any]:
    return env["api"].engine.get(who("publisher"), job)


def sends(admin_engine, job: str) -> list[dict[str, Any]]:
    return sql(admin_engine, "SELECT * FROM channel_sends WHERE job_id=CAST(:j AS uuid) ORDER BY attempt", j=job)


def due_now(admin_engine, job: str) -> None:
    sql(admin_engine, "UPDATE publication_jobs SET next_attempt_at=now() - interval '1 minute' WHERE job_id=CAST(:j AS uuid)", j=job)


def rehearsed(env, admin_engine, account_id: str, content: dict[str, Any], fmt: str = "text_post", *, approved: bool = True) -> str:
    """A job with a text or file of its own, approved for the rehearsal only: a stand-in may take it."""
    sha, aid = content.get("media_sha256") or hashlib.sha256(content["text"].encode()).hexdigest(), uuid.uuid4()
    if approved:
        sql(admin_engine, "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256, author_id, approver_id, approver_role,"
            " approver_human, approver_kind, risk_class, level, decision, source, synthetic) VALUES (:a, :t, :b, :p, 'rehearsal', :h, 'agent:A15', 'm44rel-approver',"
            " 'sandbox_approver', true, 'SANDBOX_SYNTHETIC', 'standard', 'sandbox_review', 'GO', 'SYNTHETIC', true)", a=aid, t=T1, b=R.B, p=R.PROP, h=sha)
        sql(admin_engine, "INSERT INTO approval_signoffs (signoff_id, tenant_id, brand_id, approval_id, approver_actor_id, approver_user_id, human_key, approver_human,"
            " roles, capacity, decision, asset_sha256, content_version, policy, expires_at) VALUES (gen_random_uuid(), :t, :b, :a, 'm44rel-approver', :u, :k, true,"
            " '{sandbox_approver}', 'content', 'approve', :h, 1, 'single_independent', now() + interval '1 day')", t=T1, b=R.B, a=aid, u=R.USERS["approver"],
            k=f"user:{R.USERS['approver']}", h=sha)
    return env["rehearsal"].engine.submit(who("publisher"), idempotency_key=f"k-{uuid.uuid4()}", account_id=account_id, fmt=fmt, asset_sha256=sha, content=content,
                                          approval_id=str(aid) if approved else None)[1]["job_id"]


def now() -> datetime:
    return datetime.now(UTC)
