"""Targets and limits per channel and format (Mission 45, PROPOSED): the publish gate keeps the day limit, for the stand-in and for
a release by hand; a target only compares; what a figure counts is recorded by one person and approved by another.

Everything runs on the throwaway database against the stand-ins; nothing is posted or uploaded.
"""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.contracts import Scope
from brain_nexus.publishing.day_limit import DAY_FULL, bounds
from brain_nexus.publishing.engine.service import EngineError
from brain_nexus.publishing.format_settings import FormatSettings
from brain_nexus.publishing.registries.store import RegistryError, RegistryStore
from brain_nexus.publishing.youtube.performance import PiecePerformance
from brain_nexus.tests import test_m39_wa_api as WA
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests import test_m44_youtube_from_approved as Y
from brain_nexus.tests import test_m45_conversions as C
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m44_manual_release import clean, http, who  # noqa: F401 (fixtures)
from brain_nexus.tests.test_m44_manual_release import env as release_env  # noqa: F401 (fixture)
from brain_nexus.tests.test_m44_youtube_from_approved import env, quick  # noqa: F401 (fixtures)

WA_FORMAT, API = "channel_update", "/sandbox/v1/publishing/format-settings"
ADMIN = who("second", "tenant_admin")
TODAY = lambda: datetime.now(timezone.utc).date()  # noqa: E731


@pytest.fixture(autouse=True)
def no_settings_left(admin_engine):
    yield  # only these rows: the release record of the module's installation stays
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM channel_format_settings"))


def limit(env, account, per_day, fmt=WA_FORMAT, *, by=ADMIN, target=None, level="regular", version=0, reason="agreed with the client"):  # noqa: F811
    FormatSettings(env["s"].engine).save(by, account, fmt, level=level, weekly_target=target, per_day=per_day, reason=reason,
                                         expected_version=version)


def of(env, account, fmt=WA_FORMAT, start=None, end=None, by=ADMIN):  # noqa: F811
    v = FormatSettings(env["s"].engine).view(by, R.B, start or TODAY(), end or TODAY())
    return next(x for x in v["items"] if (x["account_id"], x["format"]) == (account, fmt))


def account(admin_engine) -> str:
    return WA._wa_account(admin_engine, f"m45day-{uuid.uuid4().hex[:8]}", brand=R.B, prop=R.PROP)


def go(env, admin_engine, acc):  # noqa: F811
    """A piece with its GO: (job, release, what the person saw)."""
    job, sha = R.item(env, admin_engine, account=acc)
    return job, R.upto(env, job, "GO"), R.shown(env["rel"], job), sha


def place(env, g):  # noqa: F811
    return env["rel"].place(who("publisher"), g[1], **g[2], reason="posting now")


def posted(env, g, number=1):  # noqa: F811
    env["rel"].receipt(who("publisher"), g[1], placement_url=f"{R.CHANNEL}/{number}{uuid.uuid4().int % 10**6}", asset_sha256=g[3],
                       observed_at=datetime.now(timezone.utc), note="seen in the channel")


def moved(admin_engine, job, at: datetime):
    """The day a published piece went out, set back in time."""
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE publication_jobs SET receipt = receipt || jsonb_build_object('observed_at', CAST(:a AS text)) WHERE job_id=:j AND"
                       " receipt ? 'release_id'"), {"a": at.isoformat(), "j": job})
        c.execute(text("UPDATE publication_job_events SET created_at=:a WHERE job_id=:j"), {"a": at, "j": job})


# ---- the limit at the gate -------------------------------------------------------------------------------------------------
def test_a_full_day_refuses_the_next_release_and_another_day_is_free(release_env, admin_engine):  # noqa: F811
    env, acc = release_env, account(admin_engine)
    limit(env, acc, 1)
    one = go(env, admin_engine, acc)
    assert place(env, one)["state"] == "PLACED"
    held = of(env, acc)["days"][0]
    assert (held["released"], held["published"], held["full"]) == (1, 0, True)  # a person may have posted it already
    posted(env, one)
    two = go(env, admin_engine, acc)  # request, review and GO for a later day are possible on a full day
    assert "another day" in str(R.refused(place, DAY_FULL, env, two))
    day = of(env, acc)["days"]
    assert [(d["day"], d["published"], d["planned"], d["full"], d["over"]) for d in day] == [(TODAY().isoformat(), 1, 0, True, False)]
    moved(admin_engine, one[0], datetime.now(timezone.utc) - timedelta(days=1))
    assert place(env, two)["state"] == "PLACED"  # nothing went out today any more
    assert of(env, acc)["days"][0]["released"] == 1


def test_what_was_not_posted_frees_its_place(release_env, admin_engine):  # noqa: F811
    env, acc = release_env, account(admin_engine)
    limit(env, acc, 1)
    one = go(env, admin_engine, acc)
    place(env, one)
    env["rel"].not_placed(who("publisher"), one[1], reason="the picture was wrong")
    assert of(env, acc)["days"] == []
    assert place(env, go(env, admin_engine, acc))["state"] == "PLACED"


def test_nothing_goes_out_with_a_limit_of_zero_and_everything_without_one(release_env, admin_engine):  # noqa: F811
    env, acc = release_env, account(admin_engine)
    limit(env, acc, 0)
    g = go(env, admin_engine, acc)
    R.refused(place, DAY_FULL, env, g)
    limit(env, acc, None, version=1)
    assert place(env, g)["state"] == "PLACED"
    posted(env, g)
    assert place(env, go(env, admin_engine, acc))["state"] == "PLACED"


def test_the_limit_of_one_channel_is_not_the_limit_of_another(release_env, admin_engine):  # noqa: F811
    env, acc, other = release_env, account(admin_engine), account(admin_engine)
    limit(env, acc, 0)
    assert place(env, go(env, admin_engine, other))["state"] == "PLACED"
    assert of(env, other)["per_day"] is None


def test_two_sends_at_once_take_one_place(env, admin_engine):  # noqa: F811
    acc, engine, before = Y.channel(env, admin_engine, connect=True), env["s"].engine, env["mock"].inserted
    limit(env, acc, 1, "short_video")
    both = [Y.rehearsal(env, admin_engine, acc)[0]["job_id"] for _ in range(2)]
    with ThreadPoolExecutor(2) as pool:
        got = list(pool.map(lambda j: engine.execute(who("publisher"), j), both))
    assert sorted((x["state"], x["last_code"]) for x in got) == [("HELD", DAY_FULL), ("PUBLISHED", None)]
    assert env["mock"].inserted == before + 1


def test_practice_keeps_the_limit_and_never_uses_a_real_place(env, admin_engine):  # noqa: F811
    acc, engine = Y.channel(env, admin_engine, connect=True), env["s"].engine
    limit(env, acc, 1, "short_video")
    one, two = (Y.rehearsal(env, admin_engine, acc)[0]["job_id"] for _ in range(2))
    assert engine.execute(who("publisher"), one)["state"] == "PUBLISHED"
    sent = env["mock"].inserted
    held = engine.execute(who("publisher"), two)
    assert (held["state"], held["last_code"], held["attempts"]) == ("HELD", DAY_FULL, 0) and env["mock"].inserted == sent
    x = of(env, acc, "short_video")
    assert x["days"] == [] and x["published"] == 0  # practice is no publication
    moved(admin_engine, one, datetime.now(timezone.utc) - timedelta(days=1))
    assert engine.execute(who("publisher"), two)["state"] == "PUBLISHED"


def test_the_gate_itself_holds_when_the_day_filled_up_meanwhile(env, admin_engine, monkeypatch):  # noqa: F811
    from brain_nexus.publishing.engine import service as ES

    acc, engine = Y.channel(env, admin_engine, connect=True), env["s"].engine
    job, sent = Y.rehearsal(env, admin_engine, acc)[0]["job_id"], env["mock"].inserted
    limit(env, acc, 0, "short_video")
    real, asked = ES.day_limit.day_full, []

    def first_not(conn, req):  # the look before the attempt saw a free place
        asked.append(1)
        return False if len(asked) == 1 else real(conn, req)

    monkeypatch.setattr(ES.day_limit, "day_full", first_not)
    out = engine.execute(who("publisher"), job)
    assert (out["state"], out["last_code"]) == ("HELD", DAY_FULL) and env["mock"].inserted == sent and len(asked) == 2


def test_an_unknown_result_keeps_its_place(env, admin_engine):  # noqa: F811
    acc, engine = Y.channel(env, admin_engine, connect=True), env["s"].engine
    limit(env, acc, 1, "short_video")
    one, two = (Y.rehearsal(env, admin_engine, acc)[0]["job_id"] for _ in range(2))
    engine.execute(who("publisher"), one)
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE publication_jobs SET state='RECONCILE_REQUIRED' WHERE job_id=:j"), {"j": one})
    assert engine.execute(who("publisher"), two)["last_code"] == DAY_FULL
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE publication_jobs SET state='FAILED_TERMINAL' WHERE job_id=:j"), {"j": one})
    assert engine.execute(who("publisher"), two)["state"] == "PUBLISHED"


def test_the_day_is_the_day_of_the_channel(release_env, admin_engine):  # noqa: F811
    a, b = bounds(date(2026, 3, 29), ZoneInfo("Europe/Berlin"))
    assert b - a == timedelta(hours=23)  # the clock goes forward on this day
    env, acc = release_env, account(admin_engine)
    zone = ZoneInfo("Pacific/Kiritimati")  # fourteen hours ahead
    with admin_engine.begin() as c:
        c.execute(text("UPDATE social_accounts SET timezone=:z WHERE account_id=:a"), {"z": zone.key, "a": acc})
    limit(env, acc, 1)
    one = go(env, admin_engine, acc)
    place(env, one)
    posted(env, one)
    two = go(env, admin_engine, acc)
    start = bounds(datetime.now(zone).date(), zone)[0]
    moved(admin_engine, one[0], start + timedelta(seconds=1))
    R.refused(place, DAY_FULL, env, two)
    moved(admin_engine, one[0], start - timedelta(seconds=1))
    assert place(env, two)["state"] == "PLACED"


# ---- the settings -----------------------------------------------------------------------------------------------------------
def test_a_plan_over_the_limit_is_shown_and_a_target_is_only_compared(release_env, admin_engine):  # noqa: F811
    env, acc = release_env, account(admin_engine)
    limit(env, acc, 1, target=5, level="main")
    day = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0) + timedelta(days=2)
    for _ in range(2):
        job, _sha = R.item(env, admin_engine, account=acc)
        with admin_engine.begin() as c:
            c.execute(text("UPDATE publication_jobs SET not_before=:n WHERE job_id=:j"), {"n": day, "j": job})
    x = of(env, acc, end=TODAY() + timedelta(days=6))
    assert (x["level"], x["weekly_target"], x["per_day"], x["version"], x["published"], x["planned"]) == ("main", 5, 1, 1, 0, 2)
    assert [(d["day"], d["planned"], d["full"], d["over"]) for d in x["days"]] == [(day.date().isoformat(), 2, False, True)]
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM publication_jobs WHERE account_id=:a"), {"a": acc}).scalar() == 2  # a target makes nothing


def test_who_may_set_a_limit(release_env, admin_engine):  # noqa: F811
    env, acc = release_env, account(admin_engine)
    for by, code in ((who("reviewer"), "FORBIDDEN"), (who("publisher", human=False), "FORBIDDEN"), (who("approver", "client_viewer"), "FORBIDDEN"),
                     (who("second", "tenant_admin", scope=Scope(tenant_id=R.OTHER, brand_id=None, property_id=None)), "NOT_FOUND"),
                     (who("second", "tenant_admin", scope=Scope(tenant_id=T1, brand_id="brand-other", property_id=None)), "NOT_FOUND")):
        R.refused(limit, code, env, acc, 1, by=by)
    R.refused(limit, "FORMAT_NOT_SUPPORTED", env, acc, 1, "short_video")
    R.refused(limit, "VERSION_CONFLICT", env, acc, 1, version=1)
    limit(env, acc, 1)
    R.refused(limit, "VERSION_CONFLICT", env, acc, 9)  # made from the older state
    assert of(env, acc)["per_day"] == 1
    other = who("second", "tenant_admin", scope=Scope(tenant_id=R.OTHER, brand_id=None, property_id=None))
    assert FormatSettings(env["s"].engine).view(other, R.B, TODAY(), TODAY())["items"] == []
    for a, b in ((TODAY(), TODAY() - timedelta(days=1)), (TODAY(), TODAY() + timedelta(days=90))):
        with pytest.raises(EngineError):
            FormatSettings(env["s"].engine).view(ADMIN, R.B, a, b)


def test_a_setting_is_never_changed_only_followed(release_env, admin_engine, db):  # noqa: F811
    env, acc = release_env, account(admin_engine)
    limit(env, acc, 1)
    limit(env, acc, 3, version=1, reason="the client asked for more")
    with db.scoped(T1, R.B) as c:
        assert c.execute(text("SELECT version, per_day FROM channel_format_settings WHERE account_id=:a ORDER BY version"), {"a": acc}).all() == [(1, 1), (2, 3)]
    with db.scoped(T1, "brand-other") as c:
        assert c.execute(text("SELECT count(*) FROM channel_format_settings")).scalar() == 0
    with pytest.raises(DBAPIError), admin_engine.begin() as c:
        c.execute(text("UPDATE channel_format_settings SET per_day=100 WHERE account_id=:a"), {"a": acc})


def test_over_the_api(http, admin_engine):  # noqa: F811
    acc = account(admin_engine)
    ask = {"brand_id": R.B, "start": TODAY().isoformat(), "end": TODAY().isoformat()}
    body = {"level": "main", "weekly_target": 3, "per_day": 1, "reason": "agreed with the client", "expected_version": 0}
    url = f"{API}/{acc}/{WA_FORMAT}"
    assert http.put(url, headers=WA.H_PUB, json=body).json() == {"version": 1}
    x = next(i for i in http.get(API, headers=WA.H_PUB, params=ask).json()["items"] if i["account_id"] == acc)
    assert (x["per_day"], x["weekly_target"], x["level"], x["version"], x["reason"]) == (1, 3, "main", 1, body["reason"])
    assert http.put(url, headers=WA.H_PUB, json=body).json()["error_code"] == "VERSION_CONFLICT"
    for change in ({"per_day": -1}, {"per_day": 101}, {"weekly_target": 201}, {"level": "best"}, {"reason": ""}):
        assert http.put(url, headers=WA.H_PUB, json={**body, "expected_version": 1, **change}).status_code == 422, change
    for h, code in ((WA.H_CL, 403), (WA.H_T2, 404), ({}, 401)):
        assert http.put(url, headers=h, json={**body, "expected_version": 1}).status_code == code
    assert http.get(API, headers=WA.H_CL, params=ask).status_code == 403


# ---- what a figure counts --------------------------------------------------------------------------------------------------
MEANING = {"label": "Views", "counts": "how often somebody started the video", "window": "the days of the platform, Pacific time",
           "source_url": "https://support.google.com/youtube/answer/2991785"}
chttp = C.http


def test_a_meaning_needs_a_known_figure_its_unit_and_a_source(chttp):
    for subject, change in (("youtube:happiness", {}), ("instagram:views", {}), ("views", {}), ("youtube:views", {"counts": "short"}),
                            ("youtube:views", {"source_url": "http://support.google.com/x"}), ("youtube:views", {"source_url": None}),
                            ("youtube:views", {"formula": "a / b"})):
        C.entry(chttp, "metric", subject, {**MEANING, **change}, code=422)
    r = C.entry(chttp, "metric", "youtube:views", {**MEANING, "unit": "minutes"}, code=422)
    assert r["error_code"] == "UNIT_DOES_NOT_FIT"
    made = C.entry(chttp, "metric", "youtube:average_view_duration_seconds", {**MEANING, "label": "Watched"}, approve=False)
    r = chttp.post(f"/sandbox/v1/registries/metric/entries/{made['entry_id']}/review", headers=C.H("ed"), json={"decision": "approve"})
    assert r.status_code == 403


def test_only_an_approved_meaning_is_shown_and_only_to_its_brand(env, admin_engine, db):  # noqa: F811
    acc, view = Y.channel(env, admin_engine, connect=True), PiecePerformance(env["s"].youtube_analytics).view
    seen = lambda: view(who("publisher"), acc, 7)["definitions"]  # noqa: E731
    store, checker = RegistryStore(db), who("approver", "sandbox_approver")
    e = store.record(who("publisher"), R.B, "metric", "youtube:views", MEANING)
    assert seen() == {}  # nobody else has looked at it
    with pytest.raises(RegistryError) as x:
        store.review(who("publisher", "sandbox_approver"), R.B, e["entry_id"], "APPROVED")
    assert x.value.code == "SELF_REVIEW"
    store.review(checker, R.B, e["entry_id"], "APPROVED")
    assert seen() == {"views": {**MEANING, "unit": "count"}}
    elsewhere = who("publisher", scope=Scope(tenant_id=T1, brand_id=C.B, property_id=None))
    other = store.record(elsewhere, C.B, "metric", "youtube:likes", {**MEANING, "label": "Likes"})
    store.review(who("approver", "sandbox_approver", scope=elsewhere.scope), C.B, other["entry_id"], "APPROVED")
    assert set(seen()) == {"views"}
    store.revoke(who("publisher"), R.B, "metric", "youtube:views")
    assert seen() == {}
