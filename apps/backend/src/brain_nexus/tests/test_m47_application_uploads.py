"""Uploads to YouTube by the application itself (Mission 47, PROPOSED; closed by default): the rules of a server with a stand-in for Google.

Everything a server asks for is there (signed build, cleared place, connected channel, three people), made up in the throwaway database. The
requests go through ``PublishingTransport`` as on a server; at its end stands the mock in memory. Nothing reaches Google.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.app import create_app
from brain_nexus.core import release_manifest as RM
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.core.clients import ClientError
from brain_nexus.core.contracts import Scope
from brain_nexus.core.release_records import ReleaseRecords
from brain_nexus.publishing import live_upload as LU
from brain_nexus.publishing import manual_release as MR
from brain_nexus.publishing import progress, routine_verdict
from brain_nexus.publishing.engine import due
from brain_nexus.publishing.engine.contracts import SendRefused
from brain_nexus.publishing.engine.factory import build_services
from brain_nexus.publishing.engine.service import EngineError
from brain_nexus.publishing.policy import Policies
from brain_nexus.publishing.release_platforms import ReleaseError
from brain_nexus.publishing.youtube import from_approved as YA
from brain_nexus.publishing.youtube.config import load_youtube_config
from brain_nexus.publishing.youtube.connections import ANALYTICS_SCOPE
from brain_nexus.publishing.youtube.transport import PublishingTransport, TransportDisabled
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests import test_m44_youtube_from_approved as Y
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m39_yt_api import CFG, REDIRECT, WITH_CAPTIONS, _account
from brain_nexus.tests.test_m44_manual_release import clean, who  # noqa: F401 (fixture)
from brain_nexus.tests.test_m44_manual_release import env as release_env  # noqa: F401 (fixture)
from brain_nexus.tests.test_m45_youtube_connect import OK, Google
from brain_nexus.workflows.publication import DATE_PASSED, machine_principal

SERVER = {"BN_ENV": "staging", "BN_YOUTUBE_PUBLISH_ENABLED": "1", "BN_YOUTUBE_CONNECT_ENABLED": "1", MR.SWITCH: "1"}
W = machine_principal(T1, R.B)
UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"
CATEGORIES = [uuid.uuid4(), uuid.uuid4()]
NOW = lambda: datetime.now(timezone.utc)  # noqa: E731


def services(db, settings, assets, google, *, uploads: bool, environ=SERVER):
    cfg = load_youtube_config({**CFG, "GOOGLE_CLIENT_SECRET": "test-only", **environ}.get)
    s = build_services(db, replace(settings, env="staging"), assets=assets, config=cfg, transport=PublishingTransport(
        cfg.publish_flag, uploads=uploads, connects=cfg.connect_flag, environ=environ, send=google, record=OK))
    s.live.environ = s.release.environ = environ
    return s


@pytest.fixture(scope="module")
def server(release_env, db, settings, admin_engine):  # noqa: F811
    google = Google()
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for n in CATEGORIES:
            c.execute(text("INSERT INTO taxonomy_nodes (node_id, tenant_id, level, slug, name, created_by, updated_by) VALUES (:n, 'platform-operator', 'industry',"
                           " :s, :s, 'test', 'test')"), {"n": n, "s": f"m47-{str(n)[:8]}"})
        c.execute(text("INSERT INTO brand_niche_selections (tenant_id, brand_id, node_id, is_primary, selected_by) VALUES (:t, :b, :n, true, 'test')"),
                  {"t": T1, "b": R.B, "n": CATEGORIES[0]})
    yield {**release_env, "db": db, "google": google, "mock": google.mock, "s": services(db, settings, release_env["assets"], google, uploads=True),
            "api": services(db, settings, release_env["assets"], google, uploads=False)}
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM brand_niche_selections WHERE brand_id=:b"), {"b": R.B})
        c.execute(text("DELETE FROM taxonomy_nodes WHERE node_id = ANY(:n)"), {"n": CATEGORIES})


@pytest.fixture
def env(server, admin_engine):
    """The place is cleared and its trial has started; the people and the channel of every test are its own."""
    m = server["mock"]
    m.fail_final_response = m.fail_chunk_after_store = m.fail_status_queries = 0
    m.force_privacy, m.processing_polls_before_done = None, 1
    stage(admin_engine, "canary")
    server["google"].seen.clear()
    server["s"].live.routine = server["api"].live.routine = yes
    yield server
    stage(admin_engine, "passed")
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM youtube_analytics_snapshots WHERE brand_id=:b"), {"b": R.B})
        c.execute(text("DELETE FROM youtube_connections WHERE brand_id=:b"), {"b": R.B})
        c.execute(text("DELETE FROM guardian_incidents WHERE title='m47 only for tests'"))


def yes(conn, *, asset_sha256, now, **_) -> routine_verdict.Verdict:
    """A stand-in for the AI review that passed this version; the real one belongs to ``core.ai_governance``."""
    return routine_verdict.Verdict(True, "PASSED", "verdict-for-tests", asset_sha256, now + timedelta(hours=1))


def sql(admin_engine, q: str, **a):
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        r = c.execute(text(q), a)
        return r.mappings().all() if r.returns_rows else r.rowcount


def stage(admin_engine, state: str) -> None:
    """The record of the place: ``canary`` or ``passed``, for the installed build, in force."""
    sql(admin_engine, "UPDATE release_records SET manifest_sha256=:m WHERE scope_brand=:b", m=RM.status()["manifest"]["manifest_sha256"], b=R.B)
    assert sql(admin_engine, "UPDATE release_records SET state=:s, created_at=now(), ended_at=CASE WHEN :s='passed' THEN now() END, expires_at=now() + interval '2 days'"
               " WHERE scope_brand=:b AND scope_property=:p AND platform='youtube'", s=state, b=R.B, p=R.PROP)


def channel(env, admin_engine) -> str:
    aid, yt = _account(admin_engine, f"m47-{uuid.uuid4().hex[:8]}", brand=R.B, prop=R.PROP), env["api"].youtube
    st = yt.start(who("publisher"), aid, redirect_uri=None, scopes=None)
    code = env["mock"].authorize(code_challenge=st["code_challenge"], scopes=[*WITH_CAPTIONS, ANALYTICS_SCOPE], seed=aid)
    yt.callback(who("publisher"), state=st["state"], code=code, error=None, redirect_uri=REDIRECT)
    env["google"].seen.clear()
    return aid


def planned(env, admin_engine, account: str, *, at: datetime | None = None, **decided) -> str:
    aid, *_ = Y.made(env, admin_engine)
    return YA.plan(env["api"].engine, who("publisher"), approval_id=aid, account_id=account, decisions={**Y.DECIDED, **decided},
                   idempotency_key=f"k-{uuid.uuid4()}", not_before=at)[1]["job_id"]


def released(env, job: str, state: str = "GO") -> str:
    rel, seen = env["api"].release, R.shown(env["api"].release, job)
    rid = rel.request(who("publisher"), job, reason="upload by the application", way="application")["release_id"]
    if state in ("REVIEWED", "GO"):
        rel.review(who("reviewer"), rid, **seen, **R.EV, reason="reviewed")
    if state == "GO":
        rel.go(who("go"), rid, **seen, **R.EV, reason="GO for one upload")
    return rid


def begun(env) -> int:
    """How many uploads were started at Google."""
    return sum(1 for m, u in env["google"].seen if m == "POST" and u == UPLOAD)


def held(env, job: str) -> str:
    """The worker tries; nothing may leave. Returns why."""
    got = env["s"].engine.execute(W, job)
    assert begun(env) == 0 and got["state"] == "HELD" and got["platform_ref"] is None, got
    return got["last_code"]


def job_of(env, job: str) -> dict:
    return env["api"].engine.get(who("publisher"), job)


def uploads(admin_engine, account: str) -> list[dict]:
    return sql(admin_engine, "SELECT * FROM application_uploads WHERE account_id=:a ORDER BY created_at", a=account)


def trial(env, admin_engine, account: str) -> str:
    """The single trial of the place, made and passed."""
    job = planned(env, admin_engine, account)
    released(env, job)
    assert env["s"].engine.execute(W, job)["state"] == "PUBLISHED"
    stage(admin_engine, "passed")
    env["google"].seen.clear()
    return job


def rules(env, account: str, **change) -> dict:
    """A policy for the channel, or its next version."""
    p, have = Policies(env["api"].release), {x["account_id"]: x for x in Policies(env["api"].release).view(who("publisher"), R.B)}[account]
    return p.save(who("go"), account, change, reason="what may go out here", expected_version=have["version"])


def standing(env, account: str, name: str = "go", **change) -> dict:
    body = {"fmt": "short_video", "visibility": "private", "per_day": 2, "in_all": 3, "expires_at": NOW() + timedelta(days=30),
            "reason": "ordinary short videos", "confirmed": True, **change}
    if not sql_one(env, account):
        rules(env, account)
    return env["api"].live.authorize(who(name), account, **body)


def sql_one(env, account: str) -> int:
    with env["db"].scoped(T1) as conn:
        return conn.execute(text("SELECT count(*) FROM publishing_policies WHERE account_id=:a"), {"a": account}).scalar_one()


def soon(env, admin_engine, account: str, **decided) -> str:
    """A job whose time has just come."""
    job = planned(env, admin_engine, account, at=(at := in_a_moment(admin_engine)), **decided)
    wait_for(admin_engine, at)
    return job


def in_a_moment(admin_engine) -> datetime:
    """One second ahead of the later of the two clocks: the database in its container and this computer may differ."""
    return max(NOW(), sql(admin_engine, "SELECT clock_timestamp() AS at")[0]["at"]) + timedelta(seconds=1)


def wait_for(admin_engine, at: datetime) -> None:
    while min(NOW(), sql(admin_engine, "SELECT clock_timestamp() AS at")[0]["at"]) <= at:
        time.sleep(0.1)


def code(fn, *a, **kw) -> str:
    with pytest.raises((EngineError, ClientError, ReleaseError)) as e:
        fn(*a, **kw)
    return e.value.code


# ---- the first upload of a place -------------------------------------------------------------------------------------
def test_the_single_trial_from_the_request_to_its_receipt(env, admin_engine):
    account = channel(env, admin_engine)
    job = planned(env, admin_engine, account)
    status = env["api"].release.status(who("publisher"), job)
    assert status["upload"]["switched_on"] and not status["upload"]["ready"] and [m["code"] for m in status["upload"]["missing"]] == ["NEEDS_GO"]
    rid = released(env, job)
    assert env["api"].release.status(who("publisher"), job)["upload"]["ready"]
    assert code(env["api"].release.place, who("publisher"), rid, **R.shown(env["api"].release, job), reason="by hand") == "SENT_BY_THE_APPLICATION"
    assert due.send_due(env["s"]) == {"PUBLISHED": 1} and begun(env) == 1
    j = job_of(env, job)
    assert (j["state"], j["synthetic"], j["receipt"]["synthetic"], j["receipt"]["source"], j["receipt"]["privacy_status"]) == (
        "PUBLISHED", False, False, "PROVIDER", "private"), j
    assert j["platform_ref"] in env["mock"].videos
    (u,) = uploads(admin_engine, account)
    assert (u["state"], u["canary"], u["basis"], u["video_id"], u["seen_visibility"]) == ("PUBLISHED", True, "GO", j["platform_ref"], "private")
    last = env["api"].release.status(who("publisher"), job)["release"]
    assert (last["state"], last["outcome"], last["way"]) == ("CLOSED", "PUBLISHED", "application")
    assert last["placement_url"].endswith(j["platform_ref"])
    # the pages say who uploaded it, and that nobody can see it yet
    with env["db"].scoped(T1) as conn:
        assert progress.of_jobs(conn, T1, [job])[job]["key"] == "UPLOADED_BY_APP"
    assert not due.send_due(env["s"]) and begun(env) == 1  # and never again
    # the next one waits until a person recorded the trial as passed, whatever people released
    second = planned(env, admin_engine, account)
    env["google"].seen.clear()
    assert code(released, env, second) == "TRIAL_WAITS" and held(env, second) == "TRIAL_WAITS"
    view = env["api"].live.overview(who("publisher"), account)
    assert (view["stage"], view["missing"][0]["code"]) == ("trial", "TRIAL_WAITS") and "page Releases" in view["missing"][0]["who"]
    stage(admin_engine, "passed")
    assert env["api"].live.overview(who("publisher"), account)["stage"] == "open"
    released(env, second)
    assert due.send_due(env["s"]) == {"PUBLISHED": 1} and [x["canary"] for x in uploads(admin_engine, account)] == [True, False]


def test_a_trial_without_a_receipt_cannot_be_called_passed(env, admin_engine):
    account = channel(env, admin_engine)
    job = planned(env, admin_engine, account)
    released(env, job)
    env["mock"].fail_final_response = 1
    env["mock"].fail_status_queries = 50
    assert env["s"].engine.execute(W, job)["state"] == "RECONCILE_REQUIRED"
    (r,) = sql(admin_engine, "SELECT * FROM release_records WHERE scope_brand=:b AND scope_property=:p AND platform='youtube'", b=R.B, p=R.PROP)
    records = ReleaseRecords(env["db"], env["s"].engine.settings)
    assert code(records._upload_is_known, dict(r)) == "UPLOAD_NOT_CONFIRMED"
    env["mock"].fail_status_queries = 0
    assert env["s"].engine.reconcile(W, job)["state"] == "PUBLISHED"
    records._upload_is_known(dict(r))


# ---- every single gate -------------------------------------------------------------------------------------------------
INCIDENT = ("INSERT INTO guardian_incidents (tenant_id, brand_id, title, severity, what_happened, scope_level, scope_key, opened_by, opened_key)"
            " VALUES (:t, :b, 'm47 only for tests', 'warning', 'made up, only for tests', :l, :k, 'incident-person', 'user:incident-person')")
GATES = {
    "RELEASE_NOT_CLEARED/ended": "UPDATE release_records SET created_at = now() - interval '3 days', expires_at = now() - interval '1 minute' WHERE scope_brand=:b AND platform='youtube'",
    "RELEASE_NOT_CLEARED/withdrawn": "UPDATE release_records SET state = 'withdrawn', ended_at = now() WHERE scope_brand=:b AND platform='youtube'",
    "RELEASE_NOT_CLEARED/other build": "UPDATE release_records SET manifest_sha256 = repeat('0', 64) WHERE scope_brand=:b AND platform='youtube'",
    "ACCOUNT_NOT_CONNECTED/gone": "UPDATE youtube_connections SET status = 'revoked', revoked_at = now(), refresh_token_ref = NULL, access_token_ref = NULL WHERE account_id=:a",
    "ACCOUNT_NOT_CONNECTED/stand-in": "UPDATE youtube_connections SET synthetic = true WHERE account_id=:a",
    "NEEDS_GO/ran out": "UPDATE manual_releases SET expires_at = now() - interval '1 minute' WHERE job_id=:j",
    "NEEDS_GO/taken back": "UPDATE manual_releases SET state = 'REVOKED' WHERE job_id=:j",
    "GO_PENDING/no GO": "UPDATE manual_releases SET state = 'REVIEWED' WHERE job_id=:j",
    "GO_FOR_SOMETHING_ELSE/time": "UPDATE publication_jobs SET not_before = now() - interval '1 minute' WHERE job_id=:j",
    "GO_FOR_SOMETHING_ELSE/file": "UPDATE manual_releases SET asset_sha256 = repeat('0', 64) WHERE job_id=:j",
    "GO_FOR_SOMETHING_ELSE/words": "UPDATE manual_releases SET content_sha256 = repeat('0', 64) WHERE job_id=:j",
    "GO_FOR_SOMETHING_ELSE/channel": "UPDATE youtube_connections SET youtube_channel_id = 'UC' || repeat('z', 22) WHERE account_id=:a",
    "GO_FOR_SOMETHING_ELSE/visibility": "UPDATE manual_releases SET visibility = 'public' WHERE job_id=:j",
}


@pytest.mark.parametrize("gate", sorted(GATES))
def test_every_missing_gate_holds_the_upload(env, admin_engine, gate):
    account = channel(env, admin_engine)
    job = planned(env, admin_engine, account)
    released(env, job)
    q = GATES[gate]
    assert sql(admin_engine, q, **{k: v for k, v in {"b": R.B, "a": account, "j": job}.items() if f":{k}" in q})
    assert held(env, job) == gate.partition("/")[0]
    assert uploads(admin_engine, account) == [] and not due.send_due(env["s"], again_s=600)


def test_every_switch_on_and_no_person_sends_nothing(env, admin_engine, monkeypatch):
    """All switches of a server, a real kind of connection, and a program that keeps the request people once released: they took it back."""
    for k in ("BN_LIVE_PUBLISHING", "BN_PROVIDER_REAL_ENABLED", "BN_YOUTUBE_REAL_TRANSPORT", "BN_PUBLISHER_WORKER_ENABLED", *(x for x in SERVER if x != "BN_ENV")):
        monkeypatch.setenv(k, "1")
    account, e = channel(env, admin_engine), env["s"].engine
    never, job = planned(env, admin_engine, account), planned(env, admin_engine, account)
    rid, ad = released(env, job), e.adapter("youtube")
    assert ad.capabilities().synthetic is False
    with env["db"].scoped(T1, R.B) as conn:
        j = e._job(conn, T1, job)
        got = e._permission(conn, j)
        assert not isinstance(got, str) and e._permission(conn, e._job(conn, T1, never)) == "NEEDS_GO"
    dp = e._delivery_principal(W, j)
    kept = e._request(dp, j, f"pub:{job}:1", got)
    env["api"].release.revoke(who("go"), rid, reason="we do not want it")
    for req, why in ((None, "REAL_SEND_REQUIRES_LIVE_GATE"), (e._request(dp, j, f"pub:{job}:1"), "REAL_SEND_REQUIRES_LIVE_GATE"), (kept, "NEEDS_GO")):
        with pytest.raises(SendRefused) as no:
            e._guard(W, dp, j, ad, req, 1)()
        assert no.value.code == why
    assert held(env, never) == held(env, job) == "NEEDS_GO"
    assert uploads(admin_engine, account) == [] and env["google"].seen == [] and not due.send_due(env["s"], again_s=600)


@pytest.mark.parametrize("gate", ["T19", "T47"])
def test_without_the_check_or_the_independent_check_nothing_leaves(env, admin_engine, gate):
    account = channel(env, admin_engine)
    job = planned(env, admin_engine, account)
    released(env, job)
    gone = sql(admin_engine, "UPDATE release_decisions SET decision='HOLD' WHERE gate=:g AND release_id IN (SELECT release_id FROM release_records WHERE"
               " scope_brand=:b AND scope_property=:p AND platform='youtube') RETURNING seq", g=gate, b=R.B, p=R.PROP)
    try:
        assert gone and held(env, job) == "RELEASE_NOT_CLEARED"
    finally:
        sql(admin_engine, "UPDATE release_decisions SET decision='GO' WHERE seq = ANY(:s)", s=[x["seq"] for x in gone])


def test_rights_taken_away_and_an_owner_stop_hold_it(env, admin_engine):
    account = channel(env, admin_engine)
    job = planned(env, admin_engine, account)
    released(env, job)
    sha = job_of(env, job)["content"]["media_sha256"]
    sql(admin_engine, "UPDATE media_rights_decisions SET decision='REVOKED' WHERE sha256=:s", s=sha)
    assert held(env, job)
    sql(admin_engine, "UPDATE media_rights_decisions SET decision='CLEARED' WHERE sha256=:s", s=sha)
    sql(admin_engine, "INSERT INTO kill_switches (level, key, enabled) VALUES ('platform', 'youtube', false)")
    try:
        got = env["s"].engine.execute(W, job)
        assert got["state"] != "PUBLISHED" and begun(env) == 0
    finally:
        sql(admin_engine, "DELETE FROM kill_switches WHERE level='platform' AND key='youtube'")


@pytest.mark.parametrize(("whose", "level", "key", "holds"), [
    (T1, "brand", R.B, True), (T1, "tenant", T1, True), ("platform-operator", "platform", "youtube", True), ("platform-operator", "global", "*", True),
    ("platform-operator", "platform", "whatsapp", False), ("platform-operator", "tenant", R.OTHER, False), (R.OTHER, "tenant", R.OTHER, False)])
def test_an_open_incident_holds_exactly_what_it_concerns(env, admin_engine, whose, level, key, holds):
    account = channel(env, admin_engine)
    job = planned(env, admin_engine, account)
    released(env, job)
    sql(admin_engine, INCIDENT, t=whose, b=R.B if level == "brand" else None, l=level, k=key)
    if holds:
        assert held(env, job) == "INCIDENT_OPEN"
    else:
        assert env["s"].engine.execute(W, job)["state"] == "PUBLISHED"


def test_only_the_worker_of_a_switched_on_server_sends(env, admin_engine, db, settings):
    account = channel(env, admin_engine)
    job = planned(env, admin_engine, account)
    released(env, job)
    got = env["api"].engine.execute(who("second"), job)  # a person presses the button in the API
    assert (got["state"], got["last_code"], begun(env)) == ("HELD", "UPLOADS_RUN_IN_WORKER", 0)
    assert due.send_due(env["api"]) == {}
    for environ in ({**SERVER, "BN_YOUTUBE_PUBLISH_ENABLED": "0"}, {**SERVER, "BN_ENV": "dev"}, {"BN_ENV": "staging"}):
        off = services(db, settings, env["assets"], env["google"], uploads=True, environ=environ)
        assert not off.live.on("youtube") and not off.live.sends_any() and due.send_due(off) == {}
        got = off.engine.execute(W, job)
        assert got["state"] != "PUBLISHED" and begun(env) == 0
        assert code(off.release.request, who("publisher"), job, reason="closed", way="application") == "MANUAL_RELEASE_CLOSED"
    assert due.send_due(env["s"], again_s=0) == {"PUBLISHED": 1}


def test_the_trial_is_private(env, admin_engine):
    account = channel(env, admin_engine)
    job = planned(env, admin_engine, account, privacy_status="public")
    assert code(released, env, job) == "TRIAL_PRIVATE_ONLY" and held(env, job) == "TRIAL_PRIVATE_ONLY"


# ---- the database itself -----------------------------------------------------------------------------------------------
def test_the_database_refuses_what_the_program_would_never_ask(env, admin_engine):
    account = channel(env, admin_engine)
    trial(env, admin_engine, account)
    (first,) = uploads(admin_engine, account)
    other = planned(env, admin_engine, account)
    j = job_of(env, other)
    row = {**first, "upload_id": uuid.uuid4(), "job_id": other, "asset_sha256": j["asset_sha256"], "state": "SENDING", "video_id": None,
           "seen_visibility": None, "ended_at": None}
    cols = list(row)
    put = f"INSERT INTO application_uploads ({', '.join(cols)}) VALUES ({', '.join(':' + c for c in cols)})"

    def tried(**change) -> str:
        with pytest.raises(DBAPIError) as e, admin_engine.begin() as c:
            c.execute(text(put), {**row, **change})
        return str(e.value.orig)

    assert "not released" in tried()                                     # a second trial after the first
    assert "no GO names" in tried(canary=False)                          # the GO of another job
    assert "exactly its job" in tried(canary=False, visibility="public")
    assert "exactly its job" in tried(canary=False, asset_sha256="0" * 64)
    assert "not released" in tried(canary=False, manifest_sha256="0" * 64)
    with pytest.raises(DBAPIError, match="only closed, once"), admin_engine.begin() as c:
        c.execute(text("UPDATE application_uploads SET state='NOT_SENT', video_id=NULL WHERE upload_id=:u"), {"u": first["upload_id"]})
    with pytest.raises(DBAPIError), admin_engine.begin() as c:
        c.execute(text("DELETE FROM application_uploads"))
    with pytest.raises(DBAPIError, match="placed release"), admin_engine.begin() as c:  # nobody calls a job really published without its upload
        c.execute(text("UPDATE publication_jobs SET state='PUBLISHED' WHERE job_id=:j"), {"j": other})


# ---- the standing authorization ------------------------------------------------------------------------------------------
def test_ordinary_videos_go_out_by_themselves_after_the_trial(env, admin_engine):
    account = channel(env, admin_engine)
    assert code(standing, env, account) == "TRIAL_WAITS"  # never before the trial is passed
    trial(env, admin_engine, account)
    g = standing(env, account)
    assert (g["state"], g["used"], g["per_day"], g["in_all"]) == ("active", 0, 2, 3)
    job = planned(env, admin_engine, account, at=(at := in_a_moment(admin_engine) + timedelta(seconds=4)))
    assert due.send_due(env["s"]) == {}  # not before its time
    wait_for(admin_engine, at)
    assert due.send_due(env["s"]) == {"PUBLISHED": 1} and job_of(env, job)["synthetic"] is False
    u = uploads(admin_engine, account)[-1]
    assert (u["basis"], str(u["authorization_id"]), u["canary"]) == ("STANDING", g["authorization_id"], False)
    unplanned = planned(env, admin_engine, account)
    env["google"].seen.clear()
    assert held(env, unplanned) == "AUTHORIZATION_NEEDS_TIME"
    # another visibility, another format and another channel are not covered
    assert held(env, soon(env, admin_engine, account, privacy_status="public")) == "NEEDS_GO"
    # two on one day: the third waits
    assert env["s"].engine.execute(W, soon(env, admin_engine, account))["state"] == "PUBLISHED"
    env["google"].seen.clear()
    assert held(env, soon(env, admin_engine, account)) == "AUTHORIZATION_DAY_FULL"


@pytest.mark.parametrize(("change", "why"), [
    ("UPDATE upload_authorizations SET created_at = now() - interval '9 days', expires_at = now() - interval '1 minute' WHERE account_id=:a", "AUTHORIZATION_ENDED"),
    ("UPDATE upload_authorizations SET in_all = 1, per_day = 1 WHERE account_id=:a", "AUTHORIZATION_USED_UP"),
    ("UPDATE upload_authorizations SET given_by = 'm44rel-publisher' WHERE account_id=:a", "SAME_PERSON"),
    ("UPDATE upload_authorizations SET environment = 'production' WHERE account_id=:a", "NEEDS_GO"),
    ("UPDATE upload_authorizations SET channel_id = 'UC' || repeat('z', 22) WHERE account_id=:a", "NEEDS_GO"),
    ("UPDATE upload_authorizations SET format = 'long_video' WHERE account_id=:a", "NEEDS_GO"),
    ("UPDATE upload_authorizations SET category_id = :other WHERE account_id=:a", "OTHER_CATEGORY"),
    ("UPDATE approvals SET risk_class = 'regulated' WHERE brand_id = :b", "FINANCIAL_REVIEW_REQUIRED"),
    ("UPDATE properties SET risk_class = 'REGULATED' WHERE property_id = :p", "FINANCIAL_REVIEW_REQUIRED"),
])
def test_a_standing_authorization_that_does_not_fit_sends_nothing(env, admin_engine, change, why):
    account = channel(env, admin_engine)
    trial(env, admin_engine, account)
    standing(env, account)
    used = env["s"].engine.execute(W, soon(env, admin_engine, account))
    assert used["state"] == "PUBLISHED", used["last_code"]
    env["google"].seen.clear()
    job = soon(env, admin_engine, account)
    params = {"a": account, "b": R.B, "p": R.PROP, "other": CATEGORIES[1]}
    try:
        assert sql(admin_engine, change, **{k: v for k, v in params.items() if f":{k}" in change})
        assert held(env, job) == why
    finally:
        sql(admin_engine, "UPDATE properties SET risk_class='STANDARD' WHERE property_id=:p", p=R.PROP)


def test_without_a_passing_current_verdict_on_exactly_this_version_nothing_goes_out_by_itself(env, admin_engine):
    account = channel(env, admin_engine)
    trial(env, admin_engine, account)
    standing(env, account)
    job, V = soon(env, admin_engine, account), routine_verdict.Verdict
    sha, later = job_of(env, job)["asset_sha256"], NOW() + timedelta(hours=1)
    live = env["s"].live
    assert LU.LiveUploads.__dataclass_fields__["routine"].default is routine_verdict.routine_release  # what is shipped
    for no in (routine_verdict.routine_release, lambda *_, **__: V(False, "FAILED", "v", sha, later), lambda *_, **__: V(True, "PASSED", None, sha, later),
               lambda *_, **__: V(True, "PASSED", "v", "0" * 64, later), lambda *_, **__: V(True, "PASSED", "v", sha, None),
               lambda *_, **__: V(True, "PASSED", "v", sha, NOW() - timedelta(seconds=1))):
        live.routine = no
        assert held(env, job) == "AI_CHECK_MISSING"
    asked = {}
    live.routine = lambda conn, **kw: (asked.update(kw), yes(conn, **kw))[1]
    assert env["s"].engine.execute(W, job)["state"] == "PUBLISHED"
    assert (asked["asset_sha256"], asked["brand_id"], asked["platform"], asked["category_id"]) == (sha, R.B, "youtube", CATEGORIES[0])
    assert uploads(admin_engine, account)[-1]["verdict_ref"] == "verdict-for-tests"
    # a yes of the AI opens nothing where no person gave a standing permission
    (g,) = env["api"].live.overview(who("publisher"), account)["authorizations"]
    env["api"].live.end(who("go"), g["authorization_id"], "stop it")
    env["google"].seen.clear()
    assert held(env, soon(env, admin_engine, account)) == "AUTHORIZATION_ENDED"


def test_a_brand_without_a_category_gets_no_standing_permission(env, admin_engine):
    account = channel(env, admin_engine)
    trial(env, admin_engine, account)
    sql(admin_engine, "UPDATE brand_niche_selections SET is_primary=false WHERE brand_id=:b", b=R.B)
    try:
        assert code(standing, env, account) == "CATEGORY_NOT_ON_RECORD"
    finally:
        sql(admin_engine, "UPDATE brand_niche_selections SET is_primary=true WHERE brand_id=:b", b=R.B)


@pytest.mark.parametrize("change", ["UPDATE approvals SET risk_class = 'regulated' WHERE approval_id = :i", "UPDATE approvals SET level = 'L4_qualified_human' WHERE"
                                    " approval_id = :i", "UPDATE properties SET risk_class = 'REGULATED' WHERE property_id = :p"])
def test_a_regulated_piece_needs_its_own_go_even_with_the_signature_for_it(env, admin_engine, monkeypatch, change):
    account = channel(env, admin_engine)
    trial(env, admin_engine, account)
    standing(env, account)
    aid, *_ = Y.made(env, admin_engine)
    job = YA.plan(env["api"].engine, who("publisher"), approval_id=aid, account_id=account, decisions=Y.DECIDED, idempotency_key=f"k-{uuid.uuid4()}",
                  not_before=(at := in_a_moment(admin_engine)))[1]["job_id"]
    sql(admin_engine, "INSERT INTO approval_signoffs (signoff_id, tenant_id, brand_id, approval_id, approver_actor_id, approver_user_id, human_key, approver_human, roles,"
        " capacity, decision, asset_sha256, content_version, policy, expires_at) SELECT gen_random_uuid(), tenant_id, brand_id, approval_id, 'm44rel-finance', :u,"
        " :k, true, '{financial_reviewer}', 'financial', 'approve', asset_sha256, 1, 'single_independent', now() + interval '1 day' FROM approvals WHERE"
        " approval_id = :i", u=R.USERS["finance"], k=f"user:{R.USERS['finance']}", i=aid)
    wait_for(admin_engine, at)
    try:
        assert sql(admin_engine, change, **({"i": aid} if ":i" in change else {"p": R.PROP}))
        assert held(env, job) == "COUNTRY_NOT_CLEARED"  # as shipped: no record of a country exists
        asked = {}
        monkeypatch.setattr(routine_verdict, "eligible", lambda conn, **kw: asked.update(kw))
        assert held(env, job) == "NEEDS_OWN_GO"
        assert (asked["regulated"], asked["account_id"], asked["platform"], asked["brand_id"]) == (True, account, "youtube", R.B)
        monkeypatch.undo()
        sql(admin_engine, "UPDATE publication_jobs SET not_before = now() + interval '1 hour' WHERE job_id=:j", j=job)
        released_code = code(released, env, job)  # and a GO of people does not replace that record
        assert released_code == "COUNTRY_NOT_CLEARED"
    finally:
        sql(admin_engine, "UPDATE properties SET risk_class='STANDARD' WHERE property_id=:p", p=R.PROP)


def test_paid_promotion_and_content_for_children_need_their_own_go(env, admin_engine):
    account = channel(env, admin_engine)
    trial(env, admin_engine, account)
    standing(env, account)
    for own in ({"paid_promotion": True}, {"self_declared_made_for_kids": True}):
        assert held(env, soon(env, admin_engine, account, **own)) == "NEEDS_OWN_GO"


def test_an_authorization_ends_at_once_and_is_exact(env, admin_engine):
    account = channel(env, admin_engine)
    trial(env, admin_engine, account)
    assert code(standing, env, account, expires_at=NOW() - timedelta(minutes=1)) == "VALIDATION_FAILED"
    assert code(standing, env, account, per_day=4) == "VALIDATION_FAILED"
    assert code(standing, env, account, confirmed=False) == "CONFIRMATION_REQUIRED"
    assert code(standing, env, account, fmt="channel_update") == "VALIDATION_FAILED"
    assert code(standing, env, account, automation_id=str(uuid.uuid4())) == "NOT_FOUND"
    for no in (who("publisher"), who("go", human=False), who("go", session_id=None)):
        assert code(env["api"].live.authorize, no, account, fmt="short_video", visibility="private", per_day=1, reason="not allowed", confirmed=True) in (
            "RELEASE_ROLE_REQUIRED", "SIGNED_IN_PERSON_REQUIRED", "WORKLOAD_IDENTITY_REFUSED")
    g = standing(env, account)
    job = soon(env, admin_engine, account)
    ended = env["api"].live.end(who("reviewer"), g["authorization_id"], "stop it")
    assert (ended["state"], ended["end_reason"]) == ("ended", "stop it")
    assert env["api"].live.end(who("publisher"), g["authorization_id"], "again")["end_reason"] == "stop it"
    assert due.send_due(env["s"]) == {} and held(env, job) == "AUTHORIZATION_ENDED"
    with pytest.raises(DBAPIError), admin_engine.begin() as c:
        c.execute(text("UPDATE upload_authorizations SET in_all = 100"))
    # what an ended permission no longer covers goes with a GO of its own
    again = planned(env, admin_engine, account)
    released(env, again)
    assert env["s"].engine.execute(W, again)["state"] == "PUBLISHED"


def test_another_client_sees_and_changes_nothing(env, admin_engine):
    account = channel(env, admin_engine)
    job = trial(env, admin_engine, account)
    g = standing(env, account)
    other = {"scope": Scope(tenant_id=R.OTHER, brand_id=None, property_id=None)}
    assert code(env["api"].live.end, who("go", **other), g["authorization_id"], "not mine") == "NOT_FOUND"
    assert code(env["api"].live.overview, who("publisher", **other), account) == "NOT_FOUND"
    assert code(env["api"].live.authorize, who("go", **other), account, fmt="short_video", visibility="private", per_day=1, reason="not mine",
                confirmed=True) == "NOT_FOUND"
    assert code(Policies(env["api"].release).pause, who("go", **other), account, "not mine") == "NOT_FOUND"
    assert Policies(env["api"].release).view(who("publisher", **other), None) == []
    with env["db"].scoped(R.OTHER) as conn:
        for t in ("application_uploads", "upload_authorizations", "upload_authorization_ends", "publishing_policies", "routine_approvals", "manual_releases"):
            assert conn.execute(text(f"SELECT count(*) FROM {t}")).scalar() == 0  # noqa: S608
    assert env["api"].live.overview(who("publisher"), account)["authorizations"][0]["state"] == "active" and job


# ---- over HTTP -------------------------------------------------------------------------------------------------------------
class People(DevTokenAuthenticator):
    """Bearer <name>: the signed-in people of who; client: a person of the client."""

    def __init__(self):
        super().__init__({})

    def authenticate(self, authorization):
        name = (authorization or "").removeprefix("Bearer ")
        if name == "client":
            return who("publisher", "client_viewer")
        if name == "other":
            return who("go", scope=Scope(tenant_id=R.OTHER, brand_id=None, property_id=None))
        return who(name) if name in R.ROLES else super().authenticate(None)


def test_the_pages_ask_give_and_end_over_http(env, admin_engine, db, settings):
    app = create_app(settings=settings, db=db, authn=People())
    app.state.publishing_services = env["api"]
    http, account = TestClient(app), channel(env, admin_engine)
    ask = lambda m, path, name, **kw: http.request(m, f"/sandbox/v1/publishing{path}", headers={"Authorization": f"Bearer {name}"}, **kw)  # noqa: E731
    at, give = f"/channels/{account}/uploads", f"/channels/{account}/permissions"
    body = {"format": "short_video", "visibility": "private", "per_day": 1, "in_all": 2, "reason": "ordinary short videos", "confirmed": True}
    first = ask("GET", at, "publisher").json()
    assert (first["switched_on"], first["stage"], first["missing"], first["authorizations"]) == (True, "trial", [], []) and first["category"], first
    assert ask("POST", give, "go", json=body).json()["error_code"] == "POLICY_MISSING"
    what = {"languages": None, "days": [1, 2, 3, 4, 5, 6, 7], "min_score": 60, "expected_version": 0, "reason": "what may go out here"}
    put = f"/policies/{account}"
    assert ask("PUT", put, "publisher", json=what).status_code == 403 and ask("PUT", put, "other", json=what).status_code == 404
    for bad in ({"days": [8]}, {"days": []}, {"from_time": "09:00"}, {"min_score": 101}, {"languages": ["fr"]}, {"categories": [str(uuid.uuid4())]}):
        assert ask("PUT", put, "go", json={**what, **bad}).status_code == 422, bad
    r = ask("PUT", put, "go", json=what)
    assert r.status_code == 200 and (r.json()["version"], r.json()["state"], r.json()["rules"]["min_score"]) == (1, "active", 60), r.text
    assert ask("PUT", put, "go", json=what).status_code == 409
    assert [x["version"] for x in ask("GET", "/policies", "publisher").json()["items"] if x["account_id"] == account] == [1]
    assert ask("GET", "/policies", "client").status_code == 403
    r = ask("POST", put + "/stop", "publisher", json={"reason": "stop at once"})
    assert (r.json()["state"], r.json()["version"], r.json()["rules"]["min_score"]) == ("paused", 2, 60)
    assert ask("PUT", put, "go", json={**what, "min_score": None, "expected_version": 2}).json()["state"] == "active"
    assert ask("POST", give, "go", json=body).json()["error_code"] == "TRIAL_WAITS"
    trial(env, admin_engine, account)
    for bad in ({"per_day": 0}, {"in_all": 5001}, {"format": "text"}, {"visibility": "secret"}, {"evidence_sha256": "x"}, {"reason": ""}):
        assert ask("POST", give, "go", json={**body, **bad}).status_code == 422, bad
    assert ask("POST", give, "publisher", json=body).status_code == 403
    for name, code_ in (("client", 403), ("other", 404), ("nobody", 401)):
        assert ask("GET", at, name).status_code == code_ and ask("POST", give, name, json=body).status_code in (code_, 403), name
    r = ask("POST", give, "go", json=body)
    assert r.status_code == 201 and (r.json()["state"], r.json()["given_by"], r.json()["category"]) == ("active", "m44rel-go", first["category"]), r.text
    gid = r.json()["authorization_id"]
    seen = ask("GET", at, "publisher").json()
    assert seen["stage"] == "open" and [g["authorization_id"] for g in seen["authorizations"]] == [gid] and [u["canary"] for u in seen["uploads"]] == [True]
    end = f"/permissions/{gid}/end"
    assert ask("POST", end, "other", json={"reason": "not mine"}).status_code == 404 and ask("POST", end, "client", json={"reason": "not mine"}).status_code == 403
    assert ask("POST", end, "publisher", json={"reason": "stop it"}).json()["state"] == "ended"
    assert ask("GET", at, "publisher").json()["authorizations"][0]["end_reason"] == "stop it"


# ---- when something goes wrong ---------------------------------------------------------------------------------------------
def test_an_unclear_end_is_looked_up_and_never_sent_again(env, admin_engine):
    account = channel(env, admin_engine)
    job = planned(env, admin_engine, account)
    released(env, job)
    env["mock"].fail_final_response, env["mock"].fail_status_queries = 1, 50  # the video exists and nobody hears of it
    before = env["mock"].inserted
    assert env["s"].engine.execute(W, job)["state"] == "RECONCILE_REQUIRED" and env["mock"].inserted == before + 1
    assert code(env["s"].engine.execute, W, job) == "RECONCILIATION_REQUIRED" and due.send_due(env["s"], again_s=0) == {}
    assert [u["state"] for u in uploads(admin_engine, account)] == ["SENDING"]
    (r,) = sql(admin_engine, "SELECT release_id::text AS r, state FROM manual_releases WHERE job_id=:j", j=job)
    assert r["state"] == "PLACED" and code(env["api"].release.revoke, who("go"), r["r"], reason="too late") == "UPLOAD_NOT_SETTLED"
    env["mock"].fail_status_queries = 0
    done = env["s"].engine.reconcile(W, job)
    assert done["state"] == "PUBLISHED" and env["mock"].inserted == before + 1 and begun(env) == 1
    assert [u["state"] for u in uploads(admin_engine, account)] == ["PUBLISHED"]


def test_a_broken_connection_goes_on_where_it_stopped(env, admin_engine):
    account = channel(env, admin_engine)
    video = Y.mp4() + bytes(3 * 256 * 1024)
    aid, *_ = Y.made(env, admin_engine, video=video)
    job = YA.plan(env["api"].engine, who("publisher"), approval_id=aid, account_id=account, decisions=Y.DECIDED, idempotency_key=f"k-{uuid.uuid4()}")[1]["job_id"]
    released(env, job)
    env["mock"].fail_chunk_after_store = 1
    before, got = env["mock"].inserted, env["s"].engine.execute(W, job)
    for _ in range(3):
        if got["state"] == "PUBLISHED":
            break
        sql(admin_engine, "UPDATE publication_jobs SET next_attempt_at=NULL WHERE job_id=:j", j=job)
        got = env["s"].engine.reconcile(W, job) if got["state"] == "RECONCILE_REQUIRED" else env["s"].engine.execute(W, job)
    assert got["state"] == "PUBLISHED" and env["mock"].inserted == before + 1 and begun(env) == 1


def test_a_clearance_that_ends_during_the_upload_stops_it(env, admin_engine):
    account = channel(env, admin_engine)
    aid, *_ = Y.made(env, admin_engine, video=Y.mp4() + bytes(3 * 256 * 1024))
    job = YA.plan(env["api"].engine, who("publisher"), approval_id=aid, account_id=account, decisions=Y.DECIDED, idempotency_key=f"k-{uuid.uuid4()}")[1]["job_id"]
    released(env, job)
    google, real, before = env["google"], env["google"].mock.request, env["mock"].inserted

    def later(method, url, **kw):
        out = real(method, url, **kw)
        if method == "PUT" and kw.get("body"):  # the first part has arrived: the release of the place ends
            sql(admin_engine, "UPDATE release_records SET created_at = now() - interval '3 days', expires_at = now() - interval '1 minute' WHERE scope_brand=:b AND platform='youtube'", b=R.B)
        return out

    google.mock.request = later
    try:
        got = env["s"].engine.execute(W, job)
    finally:
        del google.mock.request
    assert got["state"] != "PUBLISHED" and env["mock"].inserted == before, got


def test_a_time_that_passed_without_a_worker_is_not_made_up(env, admin_engine):
    account = channel(env, admin_engine)
    trial(env, admin_engine, account)
    standing(env, account)
    job = soon(env, admin_engine, account)
    sql(admin_engine, "UPDATE publication_jobs SET not_before = now() - interval '3 hours' WHERE job_id=:j", j=job)
    sql(admin_engine, "UPDATE upload_authorizations SET created_at = now() - interval '4 hours' WHERE account_id=:a", a=account)
    due.send_due(env["s"])
    j = job_of(env, job)
    assert (j["state"], j["last_code"], begun(env)) == ("HELD", DATE_PASSED, 0)


def test_youtube_kept_it_private(env, admin_engine):
    """What a not yet audited project gets: the video exists, locked private. The application says so and does not call it public."""
    account = channel(env, admin_engine)
    trial(env, admin_engine, account)
    env["mock"].force_privacy = "private"
    job = planned(env, admin_engine, account, privacy_status="public")
    released(env, job)
    got = env["s"].engine.execute(W, job)
    with env["db"].scoped(T1) as conn:
        assert progress.of_jobs(conn, T1, [job])[job]["key"] == "KEPT_PRIVATE", got
    u = uploads(admin_engine, account)[-1]
    assert (u["visibility"], u["seen_visibility"], u["state"]) == ("public", "private", "PUBLISHED")


# ---- the figures of a real channel --------------------------------------------------------------------------------------------
def test_the_figures_of_a_connected_channel_are_read_and_are_no_practice(env, admin_engine):
    account = channel(env, admin_engine)
    trial(env, admin_engine, account)
    assert due.read_figures(env["api"], today=NOW())["read"] >= 1
    rows = sql(admin_engine, "SELECT s.* FROM youtube_analytics_snapshots s JOIN youtube_connections c USING (connection_id) WHERE c.account_id=:a", a=account)
    assert len(rows) >= 2 and all(r["synthetic"] is False for r in rows), rows
    seen = env["api"].youtube_analytics.w16_observations(who("publisher"), account)
    assert seen and {o["source"] for o in seen} == {"recorded_export"} and not any(o["synthetic"] for o in seen)
    env["google"].seen.clear()


# ---- the way out -----------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("method", "url", "kw", "worker", "api"), [
    ("POST", UPLOAD, {"json_body": {}, "params": {"uploadType": "resumable"}}, True, False),
    ("PUT", UPLOAD + "?upload_id=abc", {"body": b"x", "headers": {"Content-Range": "bytes 0-0/1"}}, True, False),
    ("PUT", UPLOAD + "?upload_id=abc", {"headers": {"Content-Range": "bytes */1"}}, True, True),
    ("GET", "https://www.googleapis.com/youtube/v3/videos", {"params": {"id": "x"}}, True, True),
    ("GET", "https://youtubeanalytics.googleapis.com/v2/reports", {"params": {"ids": "channel==MINE"}}, True, True),
    ("PUT", "https://www.googleapis.com/youtube/v3/videos", {"json_body": {}}, False, False),
    ("DELETE", "https://www.googleapis.com/youtube/v3/videos", {"params": {"id": "x"}}, False, False),
    ("PUT", "https://www.googleapis.com.example.test/upload/youtube/v3/videos?upload_id=a", {"body": b"x"}, False, False),
    ("POST", "https://api.example.test/v1", {"json_body": {}}, False, False),
])
def test_which_program_may_ask_google_for_what(method, url, kw, worker, api):
    for may, uploads_ in ((worker, True), (api, False)):
        seen = []
        t = PublishingTransport(True, uploads=uploads_, environ=SERVER, send=lambda m, u, **k: seen.append((m, u)), record=OK)
        if may:
            t.request(method, url, **kw)
            assert seen == [(method, url)]
        else:
            with pytest.raises(TransportDisabled):
                t.request(method, url, **kw)
            assert seen == []


def test_the_switch_and_connecting_together():
    grant = {"form": {"grant_type": "authorization_code", "code": "x"}}
    renew = {"form": {"grant_type": "refresh_token", "refresh_token": "x"}}
    token, seen = "https://oauth2.googleapis.com/token", []
    send = lambda m, u, **k: seen.append(u)  # noqa: E731
    PublishingTransport(True, uploads=True, connects=True, environ=SERVER, send=send, record=OK).request("POST", token, **grant)
    PublishingTransport(True, uploads=True, connects=False, environ=SERVER, send=send, record=OK).request("POST", token, **renew)
    assert len(seen) == 2
    for t in (PublishingTransport(True, uploads=True, connects=False, environ=SERVER, send=send, record=OK),
              PublishingTransport(True, uploads=True, connects=True, environ={**SERVER, "BN_ENV": "test"}, send=send, record=OK),
              PublishingTransport(False, uploads=True, connects=True, environ=SERVER, send=send, record=OK),
              PublishingTransport(True, uploads=True, connects=True, environ=SERVER, record=OK),  # the real way out, never under test
              PublishingTransport(True, uploads=True, connects=True, environ=SERVER, send=send, record=lambda *_: ("NO", "not approved"))):
        with pytest.raises(TransportDisabled):
            t.request("POST", token, **grant)
    assert len(seen) == 2


def test_every_word_says_what_is_missing_and_who_can_give_it():
    for c, (what, person) in LU.TEXT.items():
        assert what.endswith((".", "!")) and person and c not in what and "_" not in what + person, c
