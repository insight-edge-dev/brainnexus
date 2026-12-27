"""The shortest gap between two posts of a channel and its quiet hours (Mission 45, PROPOSED): kept by the publish gate, for the stand-in and for a release
by hand. The value is the one a person saved in the calendar; the channel is found through the entry a piece was made for.

Everything runs on the throwaway database against the stand-ins; nothing is posted or uploaded.
"""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

from brain_nexus.publishing.day_limit import QUIET, TOO_SOON, in_quiet, posting_times
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests import test_m44_youtube_from_approved as Y
from brain_nexus.tests import test_m45_format_settings as F
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m44_manual_release import clean, who  # noqa: F401 (fixtures)
from brain_nexus.tests.test_m44_manual_release import env as release_env  # noqa: F401 (fixture)
from brain_nexus.tests.test_m44_youtube_from_approved import env, quick  # noqa: F401 (fixtures)


@pytest.fixture(autouse=True)
def no_calendar_left(admin_engine):
    yield  # only what these tests wrote
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM content_calendar_entries WHERE created_by='m45-gap'"))
        c.execute(text("DELETE FROM channel_schedule_config WHERE updated_by='m45-gap'"))


def times(admin_engine, channel, gap, *, platform="whatsapp", brand=R.B):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO channel_schedule_config (tenant_id, brand_id, channel_id, platform, timezone, posts_per_week, slots,"
                       " min_gap_minutes, updated_by) VALUES (:t, :b, :c, :p, 'UTC', 7, '{10:00}', :g, 'm45-gap') ON CONFLICT (tenant_id,"
                       " brand_id, channel_id) DO UPDATE SET min_gap_minutes=:g"),
                  {"t": T1, "b": brand, "c": channel, "p": platform, "g": gap})


def planned(admin_engine, channel, job, *, platform="whatsapp", status="APPROVED"):
    """The calendar entry the piece of this job was made for."""
    with admin_engine.begin() as c:
        c.execute(text(
            "INSERT INTO content_calendar_entries (entry_id, tenant_id, brand_id, channel_id, platform, planned_date, slot_local, timezone,"
            " topic, topic_key, category, format, priority, status, source, approval_id, created_by) SELECT CAST(:e AS uuid), :t, brand_id, :c, :p,"
            " current_date, :s, 'UTC', :e, :e, 'education', 'note', 3, :st, 'manual', approval_id, 'm45-gap' FROM publication_jobs WHERE job_id=:j"),
            {"e": str(uuid.uuid4()), "t": T1, "c": channel, "p": platform, "st": status, "j": job,
             "s": f"{uuid.uuid4().int % 24:02d}:{uuid.uuid4().int % 60:02d}"})


def channel() -> str:
    return f"m45gap-{uuid.uuid4().hex[:8]}"


def ago(**kw) -> datetime:
    return datetime.now(timezone.utc) - timedelta(**kw)


def test_a_release_by_hand_waits_until_the_gap_is_over(release_env, admin_engine):  # noqa: F811
    env, acc, ch = release_env, F.account(admin_engine), channel()
    times(admin_engine, ch, 90)
    one, two = F.go(env, admin_engine, acc), None
    planned(admin_engine, ch, one[0])
    assert F.place(env, one)["state"] == "PLACED"  # the first post has nothing before it
    F.posted(env, one)
    two = F.go(env, admin_engine, acc)  # no entry of its own: the channel the account was used for counts
    assert "shortest gap" in str(R.refused(F.place, TOO_SOON, env, two))
    F.moved(admin_engine, one[0], ago(minutes=89))
    R.refused(F.place, TOO_SOON, env, two)
    F.moved(admin_engine, one[0], ago(minutes=91))
    assert F.place(env, two)["state"] == "PLACED"


def test_a_work_order_that_was_not_posted_does_not_count(release_env, admin_engine):  # noqa: F811
    env, acc = release_env, F.account(admin_engine)
    times(admin_engine, acc, 60)  # saved for the account itself
    one = F.go(env, admin_engine, acc)
    F.place(env, one)
    env["rel"].not_placed(who("publisher"), one[1], reason="the picture was wrong")
    assert F.place(env, F.go(env, admin_engine, acc))["state"] == "PLACED"


def test_without_a_saved_gap_or_with_zero_nothing_waits(release_env, admin_engine):  # noqa: F811
    env, acc, ch = release_env, F.account(admin_engine), channel()
    one = F.go(env, admin_engine, acc)
    planned(admin_engine, ch, one[0])
    F.place(env, one)
    F.posted(env, one)
    two = F.go(env, admin_engine, acc)
    times(admin_engine, ch, 60)
    R.refused(F.place, TOO_SOON, env, two)
    times(admin_engine, ch, 0)
    assert F.place(env, two)["state"] == "PLACED"


def test_another_channel_and_another_client_do_not_count(release_env, admin_engine, db):  # noqa: F811
    env, acc, other, ch = release_env, F.account(admin_engine), F.account(admin_engine), channel()
    times(admin_engine, ch, 60)
    one = F.go(env, admin_engine, acc)
    planned(admin_engine, ch, one[0])
    F.place(env, one)
    F.posted(env, one)
    assert F.place(env, F.go(env, admin_engine, other))["state"] == "PLACED"  # a post on one account does not hold another
    with db.scoped(T1, R.B) as conn:
        assert posting_times(conn, T1, R.B, acc, "whatsapp")["channel_id"] == ch
        assert posting_times(conn, T1, R.B, other, "whatsapp") is None
        assert posting_times(conn, T1, R.B, acc, "youtube") is None
        assert posting_times(conn, T1, "another-brand", acc, "whatsapp") is None
        assert conn.execute(text("SELECT current_setting('app.brand_id', true)")).scalar() == R.B  # the claim is as it was


def test_the_channel_of_the_piece_itself_comes_first(release_env, admin_engine, db):  # noqa: F811
    env, acc, near, far = release_env, F.account(admin_engine), channel(), channel()
    times(admin_engine, near, 30)
    times(admin_engine, far, 600)
    jobs = [R.item(env, admin_engine, account=acc)[0] for _ in range(2)]
    planned(admin_engine, near, jobs[0])
    planned(admin_engine, far, jobs[1])
    with admin_engine.connect() as c:
        first = c.execute(text("SELECT approval_id FROM publication_jobs WHERE job_id=:j"), {"j": jobs[0]}).scalar()
    with db.scoped(T1, R.B) as conn:
        assert posting_times(conn, T1, R.B, acc, "whatsapp", first)["channel_id"] == near
        assert posting_times(conn, T1, R.B, acc, "whatsapp")["channel_id"] == far  # the newest piece of the account


def test_practice_keeps_the_gap_without_using_an_attempt(env, admin_engine):  # noqa: F811
    acc, engine = Y.channel(env, admin_engine, connect=True), env["s"].engine
    times(admin_engine, acc, 60, platform="youtube")
    one, two = (Y.rehearsal(env, admin_engine, acc)[0]["job_id"] for _ in range(2))
    assert engine.execute(who("publisher"), one)["state"] == "PUBLISHED"
    sent = env["mock"].inserted
    held = engine.execute(who("publisher"), two)
    assert (held["state"], held["last_code"], held["attempts"]) == ("HELD", TOO_SOON, 0) and env["mock"].inserted == sent
    F.moved(admin_engine, one, ago(minutes=61))
    assert engine.execute(who("publisher"), two)["state"] == "PUBLISHED"


def test_what_the_system_sends_itself_lets_an_urgent_post_go_first(env, admin_engine):  # noqa: F811
    from brain_nexus.publishing.urgent import FIRST
    from brain_nexus.tests.test_m45_urgent_posts import news

    acc, engine = Y.channel(env, admin_engine, connect=True), env["s"].engine
    plain, fast = (Y.rehearsal(env, admin_engine, acc)[0]["job_id"] for _ in range(2))
    news(admin_engine, fast, datetime.now(timezone.utc) + timedelta(hours=1))
    sent, held = env["mock"].inserted, engine.execute(who("publisher"), plain)
    assert (held["state"], held["last_code"], held["attempts"]) == ("HELD", FIRST, 0) and env["mock"].inserted == sent
    assert engine.execute(who("publisher"), fast)["state"] == "PUBLISHED"
    assert engine.execute(who("publisher"), plain)["state"] == "PUBLISHED"


def test_two_sends_at_once_keep_the_gap(env, admin_engine):  # noqa: F811
    acc, engine, before = Y.channel(env, admin_engine, connect=True), env["s"].engine, env["mock"].inserted
    times(admin_engine, acc, 60, platform="youtube")
    both = [Y.rehearsal(env, admin_engine, acc)[0]["job_id"] for _ in range(2)]
    with ThreadPoolExecutor(2) as pool:
        got = list(pool.map(lambda j: engine.execute(who("publisher"), j), both))
    assert sorted((x["state"], x["last_code"]) for x in got) == [("HELD", TOO_SOON), ("PUBLISHED", None)]
    assert env["mock"].inserted == before + 1


def test_the_gate_itself_holds_when_a_post_went_out_meanwhile(env, admin_engine, monkeypatch):  # noqa: F811
    from brain_nexus.publishing.engine import service as ES

    acc, engine = Y.channel(env, admin_engine, connect=True), env["s"].engine
    times(admin_engine, acc, 60, platform="youtube")
    one, two = (Y.rehearsal(env, admin_engine, acc)[0]["job_id"] for _ in range(2))
    engine.execute(who("publisher"), one)
    sent, real, asked = env["mock"].inserted, ES.day_limit.too_soon, []

    def first_not(conn, req):  # the look before the attempt saw no post
        asked.append(1)
        return False if len(asked) == 1 else real(conn, req)

    monkeypatch.setattr(ES.day_limit, "too_soon", first_not)
    out = engine.execute(who("publisher"), two)
    assert (out["state"], out["last_code"]) == ("HELD", TOO_SOON) and env["mock"].inserted == sent and len(asked) == 2


# ---- quiet hours ------------------------------------------------------------------------------------------------------------


def hush(admin_engine, channel, start, end, *, platform="whatsapp", brand=R.B, zone="UTC"):
    """Quiet from ``start`` to ``end`` minutes from now, on the clock of the channel."""
    now = datetime.now(ZoneInfo(zone))
    times(admin_engine, channel, 0, platform=platform, brand=brand)
    with admin_engine.begin() as c:
        c.execute(text("UPDATE channel_schedule_config SET timezone=:z, quiet_from=:f, quiet_to=:u WHERE channel_id=:c AND brand_id=:b"),
                  {"z": zone, "c": channel, "b": brand, "f": f"{now + timedelta(minutes=start):%H:%M}", "u": f"{now + timedelta(minutes=end):%H:%M}"})


@pytest.mark.parametrize("clock,start,end,want", [
    ("21:59", "22:00", "07:00", False), ("22:00", "22:00", "07:00", True), ("00:00", "22:00", "07:00", True), ("06:59", "22:00", "07:00", True),
    ("07:00", "22:00", "07:00", False), ("13:00", "13:00", "14:00", True), ("14:00", "13:00", "14:00", False), ("12:59", "13:00", "14:00", False),
    ("03:00", None, None, False)])
def test_what_is_in_the_quiet_hours(clock, start, end, want):
    assert in_quiet(clock, start, end) is want


@pytest.mark.parametrize("zone", ["UTC", "Asia/Kolkata", "America/Los_Angeles"])  # on the clock of the channel, not of the server
def test_a_release_by_hand_waits_for_the_end_of_the_quiet_hours(release_env, admin_engine, zone):  # noqa: F811
    env, acc = release_env, F.account(admin_engine)
    one = F.go(env, admin_engine, acc)
    hush(admin_engine, acc, -60, 60, zone=zone)
    assert "quiet hours" in str(R.refused(F.place, QUIET, env, one))
    hush(admin_engine, acc, 60, -60, zone=zone)  # all day but these two hours
    assert F.place(env, one)["state"] == "PLACED"


def test_quiet_hours_hold_only_their_own_channel(release_env, admin_engine):  # noqa: F811
    env, acc, other = release_env, F.account(admin_engine), F.account(admin_engine)
    hush(admin_engine, acc, -60, 60)
    free = F.go(env, admin_engine, other)
    assert F.place(env, free)["state"] == "PLACED"
    F.posted(env, free)  # one release at a time in this installation
    R.refused(F.place, QUIET, env, F.go(env, admin_engine, acc))


def test_practice_keeps_the_quiet_hours_without_using_an_attempt(env, admin_engine):  # noqa: F811
    acc, engine = Y.channel(env, admin_engine, connect=True), env["s"].engine
    hush(admin_engine, acc, -60, 60, platform="youtube")
    one, sent = Y.rehearsal(env, admin_engine, acc)[0]["job_id"], env["mock"].inserted
    held = engine.execute(who("publisher"), one)
    assert (held["state"], held["last_code"], held["attempts"]) == ("HELD", QUIET, 0) and env["mock"].inserted == sent
    hush(admin_engine, acc, 60, -60, platform="youtube")
    assert engine.execute(who("publisher"), one)["state"] == "PUBLISHED"
