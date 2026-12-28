"""Mission 45: the calendar and the publications are one schedule: conflicts, a check before saving, and what an entry does to
the publications of its piece. Everything exists only in the throwaway database; receipts are synthetic."""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.publishing.calendar import clashes
from brain_nexus.publishing.engine.service import EngineError
from brain_nexus.publishing.platforms.limits import RetryPolicy
from brain_nexus.tests import test_m39_wa_api as WA
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests import test_m44_youtube_from_approved as Y
from brain_nexus.tests import test_m45_youtube_release as YR
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m44_manual_release import clean, who  # noqa: F401 (fixtures)
from brain_nexus.tests.test_m44_manual_release import env as release_env  # noqa: F401 (fixture)
from brain_nexus.tests.test_m44_youtube_from_approved import env, quick  # noqa: F401 (fixtures)
from brain_nexus.tests.test_m45_youtube_release import yt  # noqa: F401 (fixture)

B, CAL, PUB = R.B, "/sandbox/v1/calendar", "/sandbox/v1/publishing"
CH = f"{B}-youtube-1"
H = WA.H_PUB
DAY = date.today() + timedelta(days=40)


@pytest.fixture
def http(yt, db, settings, admin_engine):  # noqa: F811
    """The application with the services of the release tests, so that a job and its entry are one installation."""
    app = create_app(settings=settings, db=db, authn=DevTokenAuthenticator({
        k: {**v, "brand_id": B if v["brand_id"] == WA.B else v["brand_id"]} for k, v in WA.TABLE.items()}))
    app.state.publishing_services = yt["s"]
    yield TestClient(app)
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("calendar_events", "schedule_intents", "content_calendar_entries", "channel_schedule_config"):
            c.execute(text(f"DELETE FROM {t} WHERE brand_id=:b"), {"b": B})


def key() -> dict[str, str]:
    return {**H, "Idempotency-Key": f"cal-{uuid.uuid4()}"}


def entry(http, slot="10:00", day=DAY, tz="Asia/Kolkata", **over) -> dict:
    r = http.post(f"{CAL}/entries", headers=key(), json={
        "brand_id": B, "channel_id": CH, "planned_date": day.isoformat(), "slot_local": slot, "timezone": tz,
        "topic": f"A topic of its own {uuid.uuid4().hex}", **over})
    assert r.status_code == 201, r.text
    return r.json()


def read(http, e: dict) -> dict:
    return http.get(f"{CAL}/entries/{e['entry_id']}", headers=H).json()["entry"]


def move(http, e: dict, day=DAY, slot="15:00", tz="Asia/Kolkata", headers=None):
    return http.post(f"{CAL}/entries/{e['entry_id']}/reschedule", headers=headers or key(), json={
        "planned_date": day.isoformat(), "slot_local": slot, "timezone": tz, "expected_version": e["version"]})


def planned(http, yt, admin_engine, *, slot="10:00", timed=True):  # noqa: F811
    """An entry whose approved piece has a publication planned for the time of the entry."""
    e = entry(http, slot)
    aid, *_ = Y.made(yt, admin_engine, state={"entry": {"entry_id": e["entry_id"]}})
    at = datetime.fromisoformat(e["scheduled_at_utc"].replace("Z", "+00:00"))
    job = Y.YA.plan(yt["s"].engine, who("publisher"), approval_id=aid, account_id=Y.channel(yt, admin_engine), decisions=Y.DECIDED,
                    idempotency_key=f"k-{uuid.uuid4()}", not_before=at if timed else None)[1]
    return e, job["job_id"]


def job_of(http, job: str) -> dict:
    return http.get(f"{PUB}/jobs/{job}", headers=H).json()


# ---- conflicts and the check before saving -------------------------------------------------------------------------------
def row(i, at, tz="UTC", channel="c1", status="PLANNED", day="2027-01-10"):
    return {"entry_id": i, "channel_id": channel, "planned_date": day, "slot_local": at, "timezone": tz, "status": status}


def test_a_clash_is_measured_in_real_time_on_one_channel():
    found = clashes([row("a", "10:00"), row("b", "10:30"), row("c", "11:30"), row("d", "10:10", channel="c2"),
                     row("e", "10:05", status="CANCELLED")], {"c1": 60})
    assert found == {"a": ["b"], "b": ["a"]}  # exactly the gap is allowed, another channel and a cancelled entry never clash
    assert clashes([row("a", "15:30", "Asia/Kolkata"), row("b", "10:00")], {}) == {"a": ["b"], "b": ["a"]}  # one instant, two zones
    assert clashes([row("a", "15:30", "Asia/Kolkata"), row("b", "15:30")], {}) == {}
    assert clashes([row("a", "23:45"), row("b", "00:15", day="2027-01-11")], {}) == {"a": ["b"], "b": ["a"]}
    assert clashes([row("a", "10:00"), row("b", "10:00", "Etc/UTC")], {"c1": 0}) == {"a": ["b"], "b": ["a"]}
    assert clashes([row("a", "02:30", "America/New_York", day="2027-03-14"), row("b", "07:30", day="2027-03-14")], {}) == {}


def test_the_list_names_clashes_from_the_stored_times(http):
    a, b, c = entry(http, "10:00"), entry(http, "10:40"), entry(http, "12:00")
    late = entry(http, "23:50")
    early = entry(http, "00:10", DAY + timedelta(days=1))
    q = {"brand_id": B, "start": DAY.isoformat(), "end": DAY.isoformat()}
    got = {e["entry_id"]: e["conflicts"] for e in http.get(f"{CAL}/entries", headers=H, params=q).json()["items"]}
    assert got == {a["entry_id"]: [b["entry_id"]], b["entry_id"]: [a["entry_id"]], c["entry_id"]: [], late["entry_id"]: [early["entry_id"]]}
    r = http.put(f"{CAL}/config/{CH}", headers=H, params={"brand_id": B}, json={
        "timezone": "Asia/Kolkata", "posts_per_week": 5, "slots": ["10:00"], "min_gap_minutes": 15})
    assert r.status_code == 200, r.text
    assert read(http, a)["conflicts"] == []  # the smallest gap of the channel decides, not a constant
    assert read(http, a)["time_passed"] is False


def test_a_time_can_be_checked_before_it_is_saved(http):
    a = entry(http, "10:00")

    def check(**q):
        r = http.get(f"{CAL}/slot", headers=H, params={"brand_id": B, "channel_id": CH, "planned_date": DAY.isoformat(),
                                                        "slot_local": "10:20", "timezone": "Asia/Kolkata", **q})
        return r.status_code, r.json()

    code, near = check()
    assert code == 200 and near["scheduled_at_utc"] == f"{DAY.isoformat()}T04:50:00.000Z" and near["past"] is False
    assert [(n["entry_id"], n["minutes"]) for n in near["conflicts"]] == [(a["entry_id"], 20)] and near["taken"] is False
    assert check(entry_id=a["entry_id"])[1]["conflicts"] == []  # an entry is no conflict of itself
    assert check(slot_local="10:00")[1]["taken"] is True
    assert check(slot_local="12:00")[1]["conflicts"] == []
    assert check(planned_date="2020-01-01")[1]["past"] is True
    twice = check(planned_date="2027-11-07", slot_local="01:30", timezone="America/New_York")[1]
    assert "first occurrence" in twice["notes"][0]
    assert check(planned_date="2027-03-14", slot_local="02:30", timezone="America/New_York")[1]["error_code"] == "NONEXISTENT_LOCAL_TIME"
    assert check(timezone="Mars/Base")[1]["error_code"] == "INVALID_TIMEZONE"
    assert check(channel_id=f"{B}-instagram")[1]["error_code"] == "PLATFORM_DISABLED"
    assert check(slot_local="25:00")[0] in (400, 422)
    q = {"brand_id": B, "channel_id": CH, "planned_date": DAY.isoformat(), "slot_local": "10:20"}
    assert http.get(f"{CAL}/slot", params=q).status_code == 401
    assert http.get(f"{CAL}/slot", params=q, headers=WA.H_T2).status_code in (403, 404)  # another client


def test_an_entry_is_not_moved_into_the_past(http):
    e = entry(http)
    r = move(http, e, date.today() - timedelta(days=1))
    assert (r.status_code, r.json()["error_code"]) == (422, "SLOT_IN_PAST") and read(http, e)["version"] == e["version"]


# ---- an entry and the publications of its piece -----------------------------------------------------------------------------
def test_the_publication_moves_with_its_entry(http, yt, admin_engine):  # noqa: F811
    e, job = planned(http, yt, admin_engine)
    got = read(http, e)
    assert got["publication_planned_for"] == e["scheduled_at_utc"] and got["publication_progress"]["key"] == "PLANNED"
    before = job_of(http, job)
    r = move(http, e, DAY + timedelta(days=2))
    assert r.status_code == 200, r.text
    got, after = read(http, e), job_of(http, job)
    assert after["not_before"] == got["publication_planned_for"] == got["scheduled_at_utc"] != e["scheduled_at_utc"]
    same = ("content", "asset_sha256", "approval_id", "state", "idempotency_key", "request_sha256", "attempts")
    assert {k: after[k] for k in same} == {k: before[k] for k in same}
    moved = [x for x in http.get(f"{PUB}/jobs/{job}/history", headers=H).json()["items"] if x["event"] == "moved"]
    assert [(x["detail"]["from"], x["detail"]["to"]) for x in moved] == [(before["not_before"], after["not_before"])]
    ev = http.get(f"{CAL}/entries/{e['entry_id']}", headers=H).json()["events"][-1]
    assert ev["kind"] == "rescheduled" and ev["payload"]["publications"] == [job]
    # a job that belongs to an entry never gets a time of its own
    r = http.post(f"{PUB}/jobs/{job}/reschedule", headers=H, json={"not_before": (datetime.now(timezone.utc) + timedelta(days=9)).isoformat()})
    assert (r.status_code, r.json()["error_code"]) == (409, "MOVE_IN_CALENDAR") and job_of(http, job) == after


def test_a_publication_without_a_time_is_left_alone_by_a_move(http, yt, admin_engine):  # noqa: F811
    e, job = planned(http, yt, admin_engine, timed=False)
    before = job_of(http, job)
    assert move(http, e).status_code == 200 and job_of(http, job) == before


def test_cancelling_an_entry_cancels_its_publication(http, yt, admin_engine):  # noqa: F811
    e, job = planned(http, yt, admin_engine)
    r = http.post(f"{CAL}/entries/{e['entry_id']}/cancel", headers=key(), json={"reason": "not needed any more"})
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED", r.text
    after = job_of(http, job)
    assert after["state"] == "CANCELLED" and read(http, e)["publication_progress"]["key"] == "CANCELLED"
    with pytest.raises(EngineError) as x:
        yt["s"].engine.move(who("publisher"), job, datetime.now(timezone.utc) + timedelta(days=9))
    assert x.value.code == "NOT_MOVABLE"


def test_a_released_or_unknown_publication_holds_its_entry(http, yt, admin_engine):  # noqa: F811
    e, job = planned(http, yt, admin_engine)
    rid = YR.upto(yt, job, "GO")
    r = move(http, e)
    assert (r.status_code, r.json()["error_code"]) == (409, "RELEASED_FOR_THIS_TIME")
    assert read(http, e)["version"] == e["version"] and job_of(http, job)["not_before"] == e["scheduled_at_utc"]  # both or none
    with admin_engine.begin() as c:  # the day has come
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE publication_jobs SET not_before = now() - interval '1 minute' WHERE job_id=:j"), {"j": job})
    yt["rel"].place(who("publisher"), rid, **R.shown(yt["rel"], job), reason="uploading now")

    def both():
        cancel = http.post(f"{CAL}/entries/{e['entry_id']}/cancel", headers=key(), json={"reason": "too late"})
        return {(x.status_code, x.json()["error_code"]) for x in (move(http, e), cancel)}

    assert both() == {(409, "PUBLICATION_OPEN")}
    YR.receipt(yt, rid, job, f"https://youtu.be/{YR.vid()}")
    assert both() == {(409, "ALREADY_PUBLISHED")}
    assert read(http, e)["version"] == e["version"] and read(http, e)["status"] == e["status"]


def test_other_people_change_neither_entry_nor_publication(http, yt, admin_engine):  # noqa: F811
    e, job = planned(http, yt, admin_engine)
    at = {"not_before": (datetime.now(timezone.utc) + timedelta(days=9)).isoformat()}
    for h, codes in ((WA.H_T2, (404,)), (WA.H_CL, (403, 404)), ({}, (401,))):
        assert move(http, e, headers={**h, "Idempotency-Key": f"cal-{uuid.uuid4()}"}).status_code in codes, h
        assert http.post(f"{PUB}/jobs/{job}/reschedule", headers=h, json=at).status_code in codes, h
    assert read(http, e)["version"] == e["version"] and job_of(http, job)["not_before"] == e["scheduled_at_utc"]


def test_a_publication_without_an_entry_is_moved_on_its_own(http, yt, admin_engine):  # noqa: F811
    aid, *_ = Y.made(yt, admin_engine)
    job = Y.YA.plan(yt["s"].engine, who("publisher"), approval_id=aid, account_id=Y.channel(yt, admin_engine), decisions=Y.DECIDED,
                    idempotency_key=f"k-{uuid.uuid4()}", not_before=datetime.now(timezone.utc) + timedelta(days=2))[1]["job_id"]

    def to(at):
        return http.post(f"{PUB}/jobs/{job}/reschedule", headers=H, json={"not_before": at.isoformat()})

    now = datetime.now(timezone.utc)
    r = to(now + timedelta(days=5))
    assert r.status_code == 200 and r.json()["not_before"][:16] == (now + timedelta(days=5)).strftime("%Y-%m-%dT%H:%M"), r.text
    assert r.json()["progress"]["key"] == "PLANNED"
    assert to(now - timedelta(minutes=1)).json()["error_code"] == "SCHEDULE_IN_PAST"
    assert to(now + timedelta(days=500)).json()["error_code"] == "SCHEDULE_TOO_FAR"


# ---- the timer of the workflow ------------------------------------------------------------------------------------------------
def test_the_running_workflow_follows_the_moved_time(yt, admin_engine):  # noqa: F811
    """On a real Temporal server, to the stand-in: a job moved later is not sent at its old time, and exactly once at the new."""
    from temporalio.worker import Worker

    from brain_nexus.workflows.publication import PublicationActivities, PublicationInput, PublicationWorkflow
    from brain_nexus.workflows.worker import connect

    account = Y.channel(yt, admin_engine, connect=True)
    aid, s, video = Y.made(yt, admin_engine, kind="SANDBOX_SYNTHETIC")
    first = datetime.now(timezone.utc) + timedelta(seconds=15)
    body = {**Y.DECIDED, "format": "short_video", "title": s["title"], "description": Y.description(s, []), "media_sha256": video,
            "privacy_status": "private"}
    eng = yt["s"].engine
    job = eng.submit(who("publisher"), idempotency_key=f"k-{uuid.uuid4()}", account_id=account, fmt="short_video", content=body,
                     asset_sha256=Y.approved_sha(admin_engine, aid), approval_id=aid, not_before=first)[1]
    acts, queue = PublicationActivities(yt["s"]), f"proto-m45cal-{uuid.uuid4().hex[:10]}"
    sent = yt["mock"].inserted

    async def run():
        client = await connect()
        with ThreadPoolExecutor(max_workers=2) as ex:
            async with Worker(client, task_queue=queue, workflows=[PublicationWorkflow], activity_executor=ex,
                              activities=[acts.publication_attempt, acts.publication_reconcile]):
                h = await client.start_workflow(PublicationWorkflow.run, PublicationInput(
                    T1, B, job["job_id"], not_before=job["not_before"], reconcile_backoff_s=1), id=f"m45cal-{job['job_id']}",
                    task_queue=queue, execution_timeout=timedelta(seconds=90))
                second = first + timedelta(seconds=8)
                eng.move(who("publisher"), job["job_id"], second)
                return second, await h.result()

    second, out = asyncio.run(run())
    assert out["state"] == "PUBLISHED" and yt["mock"].inserted == sent + 1, out
    assert out["history"][0]["code"] == "NOT_DUE" and datetime.now(timezone.utc) >= second
    assert json.dumps(eng.get(who("publisher"), job["job_id"])["receipt"]).count('"synthetic": true') == 1
    assert os.environ.get("BN_LIVE_PUBLISHING_ENABLED", "false").lower() != "true"


def test_a_date_that_passed_without_a_worker_is_not_made_up(yt, admin_engine, monkeypatch):  # noqa: F811
    """Its time comes and no worker runs. Back 16 minutes later it sends nothing by itself; started again by a person it goes, once."""
    from temporalio.worker import Worker

    from brain_nexus.workflows.publication import PublicationActivities, PublicationInput, PublicationWorkflow
    from brain_nexus.workflows.worker import connect

    account = Y.channel(yt, admin_engine, connect=True)
    aid, s, video = Y.made(yt, admin_engine, kind="SANDBOX_SYNTHETIC")
    body = {**Y.DECIDED, "format": "short_video", "title": s["title"], "description": Y.description(s, []), "media_sha256": video,
            "privacy_status": "private"}
    eng = yt["s"].engine
    at = datetime.now(timezone.utc) + timedelta(seconds=6)
    job = eng.submit(who("publisher"), idempotency_key=f"k-{uuid.uuid4()}", account_id=account, fmt="short_video", content=body,
                     asset_sha256=Y.approved_sha(admin_engine, aid), approval_id=aid, not_before=at)[1]["job_id"]
    acts, queue, sent = PublicationActivities(yt["s"]), f"proto-m45cal-{uuid.uuid4().hex[:10]}", yt["mock"].inserted

    async def run():
        client = await connect()

        async def start(n: int):
            return await client.start_workflow(PublicationWorkflow.run, PublicationInput(T1, B, job, not_before=at.isoformat(), reconcile_backoff_s=1),
                                               id=f"m45late-{job}-{n}", task_queue=queue, execution_timeout=timedelta(seconds=90))

        early = await start(1)
        await asyncio.sleep(max(0.0, (at - datetime.now(timezone.utc)).total_seconds()) + 1)
        monkeypatch.setattr(eng, "clock", lambda: datetime.now(timezone.utc) + timedelta(minutes=16))
        with ThreadPoolExecutor(max_workers=2) as ex:
            async with Worker(client, task_queue=queue, workflows=[PublicationWorkflow], activity_executor=ex,
                              activities=[acts.publication_attempt, acts.publication_reconcile]):
                held = await early.result()
                between = (eng.get(who("publisher"), job), yt["mock"].inserted)
                return held, between, await (await start(2)).result()

    held, (then, inserted), again = asyncio.run(run())
    assert (held["state"], held["code"]) == ("HELD", "DATE_PASSED") and inserted == sent
    assert (then["state"], then["attempts"], then["receipt"]) == ("HELD", 0, None)
    assert again["state"] == "PUBLISHED" and yt["mock"].inserted == sent + 1, again


def test_a_next_try_that_passed_without_a_worker_is_not_made_up(yt, admin_engine, monkeypatch):  # noqa: F811
    """A job without a date is sent at once and the platform is busy. No worker runs at the time of the next try; back 16 minutes
    after it nothing is asked of the platform until a person starts the job again."""
    from temporalio.worker import Worker

    from brain_nexus.workflows.publication import PublicationActivities, PublicationInput, PublicationWorkflow
    from brain_nexus.workflows.worker import connect

    account = Y.channel(yt, admin_engine, connect=True)
    aid, s, video = Y.made(yt, admin_engine, kind="SANDBOX_SYNTHETIC")
    body = {**Y.DECIDED, "format": "short_video", "title": s["title"], "description": Y.description(s, []), "media_sha256": video,
            "privacy_status": "private"}
    eng, mock = yt["s"].engine, yt["mock"]
    job = eng.submit(who("publisher"), idempotency_key=f"k-{uuid.uuid4()}", account_id=account, fmt="short_video", content=body,
                     asset_sha256=Y.approved_sha(admin_engine, aid), approval_id=aid)[1]["job_id"]
    acts, queue, sent = PublicationActivities(yt["s"]), f"proto-m45cal-{uuid.uuid4().hex[:10]}", mock.inserted
    real, asked = mock._upload_init, []

    def busy(*a):
        asked.append(1)
        return mock._err(429, "rateLimitExceeded")

    monkeypatch.setattr(mock, "_upload_init", busy)
    monkeypatch.setattr(eng, "retry", RetryPolicy(base_seconds=5))

    async def run():
        client = await connect()

        async def start(n: int):
            return await client.start_workflow(PublicationWorkflow.run, PublicationInput(T1, B, job, reconcile_backoff_s=1),
                                               id=f"m45retry-{job}-{n}", task_queue=queue, execution_timeout=timedelta(seconds=180))

        with ThreadPoolExecutor(max_workers=2) as ex:
            def worker():
                return Worker(client, task_queue=queue, workflows=[PublicationWorkflow], activity_executor=ex,
                              activities=[acts.publication_attempt, acts.publication_reconcile])

            async with worker():
                first = await start(1)
                for _ in range(200):
                    tried = await asyncio.to_thread(eng.get, who("publisher"), job)
                    if tried["state"] == "FAILED_RETRYABLE":
                        break
                    await asyncio.sleep(0.1)
            n, at = len(asked), datetime.fromisoformat(tried["next_attempt_at"].replace("Z", "+00:00"))
            monkeypatch.setattr(mock, "_upload_init", real)
            await asyncio.sleep(max(0.0, (at - datetime.now(timezone.utc)).total_seconds()) + 1)
            monkeypatch.setattr(eng, "clock", lambda: datetime.now(timezone.utc) + timedelta(minutes=16))
            async with worker():
                held = await first.result()
                between = (len(asked), mock.inserted)
                monkeypatch.setattr(eng, "clock", lambda: datetime.now(timezone.utc))
                return tried, n, held, between, await (await start(2)).result()

    tried, n, held, between, again = asyncio.run(run())
    assert (tried["state"], tried["last_code"], tried["attempts"]) == ("FAILED_RETRYABLE", "RATE_LIMITED", 1), tried
    assert (held["state"], held["code"]) == ("HELD", "DATE_PASSED") and between == (n, sent), held
    assert again["state"] == "PUBLISHED" and mock.inserted == sent + 1, again


def test_a_next_try_is_held_only_when_its_own_time_is_long_over():
    from brain_nexus.workflows.publication import PublicationActivities, PublicationStep

    now = datetime.now(timezone.utc)
    ago = lambda m: (now - timedelta(minutes=m)).isoformat()  # noqa: E731

    def late(not_before, next_try, started=ago(600)):
        step = PublicationStep(T1, B, "j", started_at=started)
        eng = SimpleNamespace(clock=lambda: now, get=lambda p, j: {"not_before": not_before, "next_attempt_at": next_try},
                              preflight_hold=lambda p, j, code, detail: code)
        return PublicationActivities._too_late(eng, None, step)

    assert late(ago(60), ago(1)) is None and late(ago(14), None) is None and late(ago(1), ago(60)) is None  # moved since
    assert late(ago(60), ago(16)) == late(ago(16), None) == late(None, ago(16)) == "DATE_PASSED"
    assert late(None, None) is None and late(ago(601), None) is None  # to go at once: no time of its own passed
    assert late(ago(60), ago(30), started=ago(1)) is None  # a person started it again after both


def test_quiet_hours_are_saved_checked_and_named_for_a_planned_time(http):
    def put(**kw):
        r = http.put(f"{CAL}/config/{CH}", headers=H, params={"brand_id": B}, json={
            "timezone": "Asia/Kolkata", "posts_per_week": 5, "slots": ["10:00"], "min_gap_minutes": 15, **kw})
        return r.status_code, r.json()

    def notes(slot, tz="Asia/Kolkata"):
        r = http.get(f"{CAL}/slot", headers=H, params={"brand_id": B, "channel_id": CH, "planned_date": DAY.isoformat(), "slot_local": slot,
                                                        "timezone": tz})
        return " ".join(r.json()["notes"])

    assert "quiet" not in notes("23:00")
    code, saved = put(quiet_from="22:00", quiet_to="07:00")
    assert (code, saved["quiet_from"], saved["quiet_to"]) == (200, "22:00", "07:00")
    assert "22:00 to 07:00 (Asia/Kolkata)" in notes("23:00") and "quiet" in notes("06:59") and "quiet" not in notes("07:00")
    assert "quiet" in notes("18:00", "UTC")  # 23:30 on the clock of the channel
    for wrong in ({"quiet_from": None}, {"quiet_to": None}, {"quiet_from": "07:00"}, {"quiet_from": "22:00", "quiet_to": "22:00"},
                  {"quiet_from": "9:00", "quiet_to": "10:00"}, {"quiet_from": "09:00", "quiet_to": "11:00"}):  # the last holds the slot 10:00
        assert put(**wrong)[0] == 422
    mine = next(i for i in http.get(f"{CAL}/config", headers=H, params={"brand_id": B}).json()["items"] if i["channel_id"] == CH)
    assert (mine["quiet_from"], mine["quiet_to"]) == ("22:00", "07:00")  # a refused change changes nothing
    assert put(quiet_from=None, quiet_to=None)[1]["quiet_from"] is None and "quiet" not in notes("23:00")


def test_a_setting_that_is_not_sent_stays_as_it_is(http):
    def put(**kw):
        r = http.put(f"{CAL}/config/{CH}", headers=H, params={"brand_id": B}, json={"timezone": "Asia/Kolkata", "posts_per_week": 5, "slots": ["10:00"], **kw})
        got = r.json()
        return r.status_code, *(got.get(k) for k in ("min_gap_minutes", "quiet_from", "quiet_to"))

    assert put(min_gap_minutes=25, quiet_from="22:00", quiet_to="07:00") == (200, 25, "22:00", "07:00")
    assert put() == put(posts_per_week=2) == (200, 25, "22:00", "07:00")  # an older client that knows none of the three clears nothing
    assert put(quiet_to="06:00") == (200, 25, "22:00", "06:00") and put(min_gap_minutes=0) == (200, 0, "22:00", "06:00")
    assert put(slots=["23:00"])[0] == 422  # the kept quiet hours are checked with the new times
    assert put(quiet_from=None, quiet_to=None) == (200, 0, None, None)
    assert put(slots=["23:00"]) == (200, 0, None, None)
    assert put(min_gap_minutes=None)[0] == 422  # a gap is a number; it cannot be emptied
