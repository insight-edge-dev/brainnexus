"""Mission 45: a receipt is final, figures of one period are one series, and only a final receipt makes a publication.

Covers what the corrected reference asks of an installation: a reset or a hold never reopens a delivery that has its receipt; a
provisional or held receipt is no publication for any reader, also after a restart; equal periods are one series in which only the
next revision counts; old figures and figures of an ended connection say so; the end of a kept receipt counts. Everything runs
against the stand-in for Google in the throwaway database.
"""

from __future__ import annotations

import json

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.analytics.watchdog import incident, registry
from brain_nexus.analytics.watchdog.store import WatchdogStore
from brain_nexus.core import evidence
from brain_nexus.core.content_items import ContentCenter
from brain_nexus.core.contracts import Decision
from brain_nexus.publishing import progress as PG
from brain_nexus.publishing.engine.contracts import DeliveryResult
from brain_nexus.publishing.engine.service import EngineError
from brain_nexus.publishing.gate import PublishOutcome
from brain_nexus.publishing.youtube import analytics as AN
from brain_nexus.publishing.youtube.connections import YouTubeError
from brain_nexus.tests import test_m44_youtube_from_approved as Y
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m44_manual_release import B, clean, who  # noqa: F401 (fixtures)
from brain_nexus.tests.test_m44_manual_release import env as release_env  # noqa: F401 (fixture)
from brain_nexus.tests.test_m44_youtube_from_approved import env, quick  # noqa: F401 (fixtures)
from brain_nexus.tests.test_m45_client_view import FROM, TO, delivered
from brain_nexus.tests.test_watchdog import SINKS, svc

FINAL = "SELECT state, platform_ref, receipt, asset_sha256, version, attempts FROM publication_jobs WHERE job_id=:j"


def sql(admin_engine, q, *, force=False, **a):
    with admin_engine.begin() as c:
        if force:
            c.execute(text("SET LOCAL session_replication_role = replica"))
        r = c.execute(text(q), a)
        return r.mappings().all() if r.returns_rows else None


# ---- IR10-A: nothing reopens a delivery that has its receipt -----------------------------------------------------------
def test_no_reset_hold_or_late_answer_reopens_a_delivery(env, db, settings, admin_engine, kill_switch):  # noqa: F811
    account, job = delivered(env, admin_engine)
    engine, j = env["s"].engine, job["job_id"]
    before, sent = sql(admin_engine, FINAL, j=j), env["mock"].inserted
    events = sql(admin_engine, "SELECT count(*) AS n FROM publication_job_events WHERE job_id=:j", j=j)

    store = WatchdogStore(":memory:")  # an incident on the publisher, recovered and reset by a named person
    registry.register(store, svc(service_id="publisher", scope=f"{T1}/{B}"), actor="test", now_ms=1_000)
    _, iid = incident.open_or_suppress(store, SINKS, service=registry.get(store, "publisher"), kind="STALE_HEARTBEAT", at_ms=2_000, detail={})
    with store.tx() as c:
        c.execute("UPDATE incidents SET service_recovered_at_ms=3000 WHERE incident_id=?", (iid,))
    incident.reset(store, SINKS, iid, actor="Asha Verma", reason="service recovered", at_ms=4_000)

    with kill_switch("platform", "youtube"):
        assert engine.execute(who("second"), j)["state"] == "PUBLISHED"
    assert engine.preflight_hold(who("second"), j, "INCIDENT")["state"] == "PUBLISHED"
    for act in (lambda: engine.cancel(who("publisher"), j, "incident"), lambda: engine.reconcile(who("publisher"), j),
                lambda: engine.resolve(who("publisher"), j, published=False, platform_ref=None, reason="incident reset")):
        with pytest.raises(EngineError) as e:
            act()
        assert e.value.status == 409
    with db.scoped(T1, B) as conn:
        assert j not in engine.cancel_for_owner_toggle(conn, tenant=T1, brand=B, platform="youtube", actor="owner",
                                                       toggle={"event_id": "t", "scope": "platform"})
    for state in ("HELD", "PENDING", "RECONCILE_REQUIRED"):  # the database itself, also for its administrator
        with pytest.raises(DBAPIError, match="FINAL_RECEIPT"):
            sql(admin_engine, "UPDATE publication_jobs SET state=:s WHERE job_id=:j", s=state, j=j)
    with pytest.raises(DBAPIError, match="FINAL_RECEIPT"):
        sql(admin_engine, "UPDATE publication_jobs SET receipt='{}' WHERE job_id=:j", j=j)
    again = Y.build_services(db, replace(settings, env="staging"), assets=env["assets"], transport=env["mock"],
                             config=Y.load_youtube_config(Y.CFG.get)).engine  # after a restart
    assert again.execute(who("second"), j)["platform_ref"] == job["platform_ref"]
    assert sql(admin_engine, FINAL, j=j) == before and env["mock"].inserted == sent
    assert sql(admin_engine, "SELECT count(*) AS n FROM publication_job_events WHERE job_id=:j", j=j) == events


def test_a_positive_answer_that_comes_after_a_hold_is_not_accepted(env, admin_engine):  # noqa: F811
    """The attempt was taken over meanwhile; its late success is written down and changes nothing."""
    job, _ = Y.rehearsal(env, admin_engine, Y.channel(env, admin_engine, connect=True))
    engine, j = env["s"].engine, job["job_id"]
    sql(admin_engine, "UPDATE publication_jobs SET state='HELD', attempts=1, last_code='INCIDENT' WHERE job_id=:j", j=j)
    row = dict(sql(admin_engine, "SELECT * FROM publication_jobs WHERE job_id=:j", j=j)[0])
    ctx = engine._ctx(row, "worker", 1)
    out = engine._settle(who("second"), row, env["s"].youtube_adapter, ctx, PublishOutcome(Decision.ALLOW, "SANDBOX_DELIVERED"),
                         DeliveryResult(outcome="SUCCEEDED", code="OK", platform_ref="latevideo01", receipt={"video_id": "latevideo01"}))
    now = sql(admin_engine, FINAL, j=j)[0]
    assert out["state"] == now["state"] == "HELD" and now["platform_ref"] is None and now["receipt"] is None
    assert [r["event"] for r in sql(admin_engine, "SELECT event FROM publication_job_events WHERE job_id=:j ORDER BY seq", j=j)][-1] == "late_result"


# ---- RT01: every reader uses the final receipt only --------------------------------------------------------------------
@pytest.mark.parametrize("state", ["RECONCILE_REQUIRED", "HELD", "FAILED_TERMINAL", "DENIED"])
def test_a_provisional_receipt_is_no_publication_for_any_reader(env, db, settings, admin_engine, state):  # noqa: F811
    """An old record says "published" and the row holds a reference and a receipt, but the final state does not."""
    account, job = delivered(env, admin_engine)
    j, ref = job["job_id"], job["platform_ref"]
    env["mock"].analytics_rows = {"views": 9}
    env["s"].youtube_analytics.ingest(who("publisher"), account, start=FROM, end=TO, video_id=ref)
    sql(admin_engine, "UPDATE publication_jobs SET state=:s, synthetic=false, receipt=:r WHERE job_id=:j", force=True, s=state, j=j,
        r=json.dumps({"video_id": ref, "synthetic": False}))
    assert "published" in [r["event"] for r in sql(admin_engine, "SELECT event FROM publication_job_events WHERE job_id=:j", j=j)]
    for _ in range(2):  # the second time as after a restart
        center = ContentCenter(db, settings)
        got = center.published(who("approver"), limit=100)
        assert j not in {x["job_id"] for x in got["items"]}
        with db.scoped(T1) as conn:
            assert PG.of_jobs(conn, T1, [j])[j]["key"] not in ("PUBLISHED", "PUBLISHED_BY_HAND", "UPLOADED_PRIVATE")
            assert AN.of_jobs(conn, T1, [j]) == []
        with admin_engine.connect() as c:
            run = c.execute(text("SELECT split_part(subject_ref, ':', 2) FROM approvals WHERE approval_id=:a"), {"a": job["approval_id"]}).scalar_one()
        d = center.get(who("approver"), f"pr-{run}")
        assert d["status"] != "published" and d["published_at"] is None and d["publication"]["verified"] == [] and d["performance"]["figures"] == []
    with pytest.raises(YouTubeError) as e:
        env["s"].youtube_analytics.ingest(who("publisher"), account, start=FROM, end=TO, video_id=ref)
    assert e.value.code == "VIDEO_NOT_FOUND"


# ---- IR10-C and RL06: one series, as of a time --------------------------------------------------------------------------
def test_a_new_answer_replaces_and_never_adds_also_when_it_goes_back(env, center, admin_engine):  # noqa: F811
    account, job = delivered(env, admin_engine)
    an, p, ref = env["s"].youtube_analytics, who("publisher"), job["platform_ref"]
    seen = []
    for views in (100, 140, 100):  # YouTube corrects a figure, and corrects it back
        env["mock"].analytics_rows = {"views": views}
        made, s = an.ingest(p, account, start=FROM, end=TO, video_id=ref)
        seen.append((made, s["revision"], s["fetched_at"]))
    assert [(m, r) for m, r, _ in seen] == [(True, 1), (True, 2), (True, 3)]
    assert an.ingest(p, account, start=FROM, end=TO, video_id=ref)[0] is False  # the same answer again
    rows = [s for s in an.snapshots(p, account) if s["video_id"] == ref]
    assert [(s["revision"], s["superseded"], s["metrics"]["views"]) for s in rows] == [(3, False, 100), (2, True, 140), (1, True, 100)]
    at = datetime.fromisoformat(seen[1][2].replace("Z", "+00:00")) + timedelta(milliseconds=1)
    then = [s for s in an.snapshots(p, account, as_of=at) if not s["superseded"]]
    assert [s["metrics"]["views"] for s in then] == [140]  # what was known then
    figures = [f for f in center.get(p, item(admin_engine, job))["performance"]["figures"]]
    assert len(figures) == 1 and next(m["value"] for m in figures[0]["metrics"] if m["metric"] == "views") == 100
    with pytest.raises(YouTubeError):
        an.snapshots(p, account, as_of=datetime.now(timezone.utc) + timedelta(days=1))
    for revision in (1, 3, 9):  # only the next revision of the series is accepted
        with pytest.raises(DBAPIError, match="REVISION_ORDER"):
            sql(admin_engine, "INSERT INTO youtube_analytics_snapshots SELECT gen_random_uuid(), tenant_id, brand_id, connection_id,"
                " youtube_channel_id, level, video_id, source, period_start, period_end, metrics, availability, content_sha256, synthetic,"
                " created_by, now(), :r FROM youtube_analytics_snapshots WHERE snapshot_id=:s", r=revision, s=rows[0]["snapshot_id"])
    sql(admin_engine, "DELETE FROM youtube_analytics_snapshots WHERE video_id=:v", force=True, v=ref)  # or 0071 cannot be taken back


@pytest.fixture
def center(db, settings):
    return ContentCenter(db, settings)


def item(admin_engine, job) -> str:
    return "pr-" + sql(admin_engine, "SELECT split_part(subject_ref, ':', 2) AS r FROM approvals WHERE approval_id=:a", a=job["approval_id"])[0]["r"]


def test_old_figures_and_an_ended_connection_say_so_and_prove_nothing(env, center, admin_engine):  # noqa: F811
    account, job = delivered(env, admin_engine)
    an, p = env["s"].youtube_analytics, who("publisher")
    was = (date(2026, 10, 4), date(2026, 10, 31))
    for period, views in ((was, 1000), ((FROM, TO), 300)):
        env["mock"].analytics_rows = {"views": views}
        an.ingest(p, account, start=period[0], end=period[1])
        an.ingest(p, account, start=period[0], end=period[1], video_id=job["platform_ref"])
    got = an.proposals(p, account, (FROM, TO), was)
    assert got["proposals"] and an.compare(p, account, (FROM, TO), was)["current_figures"]["state"] == "current"

    sql(admin_engine, "UPDATE youtube_analytics_snapshots SET created_at = created_at - interval '4 days' WHERE connection_id IN"
        " (SELECT connection_id FROM youtube_connections WHERE account_id=:a)", force=True, a=account)
    got = an.proposals(p, account, (FROM, TO), was)
    assert got["proposals"] == [] and "not up to date" in got["note"]
    assert {s["state"] for s in an.snapshots(p, account)} == {"old"}
    assert {f["state"] for f in center.get(p, item(admin_engine, job))["performance"]["figures"]} == {"old"}
    observed = {o["observed_at"][:10] for o in an.w16_observations(p, account)}
    assert observed == {(datetime.now(timezone.utc) - timedelta(days=4)).strftime("%Y-%m-%d")}  # never "observed now"
    env["mock"].analytics_rows = {"views": 300}
    made, s = an.ingest(p, account, start=FROM, end=TO)  # asked again: the same answer, but fresh
    assert made and (s["revision"], s["state"]) == (2, "current")

    env["s"].youtube.revoke(who("publisher"), account, "the owner ended it")
    assert {s["state"] for s in an.snapshots(p, account)} == {"ended"}
    assert {f["state"] for f in center.get(p, item(admin_engine, job))["performance"]["figures"]} == {"ended"}
    assert an.proposals(p, account, (FROM, TO), was)["proposals"] == []
    sql(admin_engine, "DELETE FROM youtube_analytics_snapshots WHERE connection_id IN (SELECT connection_id FROM youtube_connections"
        " WHERE account_id=:a)", force=True, a=account)


# ---- IR10-E: the end of a kept receipt ----------------------------------------------------------------------------------
NOW = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
RECEIPT = {"receipt_id": "r-1", "kind": "T47", "source": "PRIVATE_ACTUAL", "synthetic": False, "observed_at": "2026-12-01T00:00:00.000Z", "digest": "a" * 64}


@pytest.mark.parametrize(("end", "over"), [
    (None, False), ("2026-12-27T12:00:01Z", False), ("2026-12-27T12:00:00Z", True), ("2026-01-01T00:00:00.000Z", True),
    ("soon", True), ("2026-12-28", True), (12, True)])  # an end without a time zone, or one nobody can read, has passed
def test_the_end_of_a_kept_receipt_counts_without_anything_else(end, over):
    assert evidence.expired({"expires_at": end}, NOW) is over  # a very old receipt: nothing but its end is known
    assert evidence.expired({**RECEIPT, "expires_at": end}, NOW) is over


def test_expired_evidence_never_opens_a_gate():
    assert evidence.validate_gate_evidence([RECEIPT]) == (True, "ok")
    assert evidence.validate_gate_evidence([RECEIPT, {**RECEIPT, "expires_at": "2026-01-01T00:00:00.000Z"}]) == (False, "EVIDENCE_EXPIRED")
    assert evidence.validate_gate_evidence([{**RECEIPT, "synthetic": True, "expires_at": "2099-01-01T00:00:00.000Z"}]) == (False, "SYNTHETIC_EVIDENCE")
