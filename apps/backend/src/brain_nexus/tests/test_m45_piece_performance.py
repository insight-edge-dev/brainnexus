"""Mission 45: a video beside comparable ones, over the same days after its publication; what the figures give reason to ask.

The videos are practice deliveries of the stand-in in the throwaway database, set back in time; no figure is a real one.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.core.contracts import Scope
from brain_nexus.memory import experiments as EX
from brain_nexus.memory.learning_center import LearningCenter
from brain_nexus.publishing.youtube import performance as PF
from brain_nexus.publishing.youtube import weak_part as WP
from brain_nexus.publishing.youtube.connections import YouTubeError
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests import test_m44_youtube_from_approved as Y
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m44_manual_release import clean, http, who  # noqa: F401 (fixtures)
from brain_nexus.tests.test_m44_manual_release import env as release_env  # noqa: F401 (fixture)
from brain_nexus.tests.test_m44_youtube_from_approved import env, quick  # noqa: F401 (fixtures)

AT = datetime(2030, 1, 7, 8, tzinfo=timezone.utc)  # a Monday morning


def video(views, *, fmt="short_video", at=AT, state="measured", seconds=20.0, language="en", watched=10.0, **metrics):
    return {"job_id": uuid.uuid4().hex, "format": fmt, "local": at, "seconds": seconds, "language": language, "state": state,
            "metrics": {**dict.fromkeys(PF.METRICS), "views": views, "average_view_duration_seconds": watched, **metrics}}


def views_of(x):
    return next(c for c in x["context"] if c["metric"] == "views")


# ---- the place of a video ----------------------------------------------------------------------------------------------
def test_a_place_needs_enough_videos_and_absent_is_not_zero():
    few = [video(v) for v in (10, 20, 30, None)]
    PF.in_context(few)
    assert {k: views_of(few[0])[k] for k in ("of", "place", "median", "missing")} == {"of": 3, "place": None, "median": None, "missing": PF.ENOUGH - 3}
    five = [*few, video(40), video(50)]
    PF.in_context(five)
    assert [views_of(x)["place"] for x in five] == [5, 4, 3, None, 2, 1] and views_of(five[0])["median"] == 30
    assert views_of(five[3])["value"] is None and views_of(five[3])["of"] == 5  # not reported: no place, and it moves nobody else's
    assert "subscribers_lost" not in {c["metric"] for c in five[0]["context"]}


def test_only_the_same_format_and_only_whole_days_are_comparable():
    xs = [video(v) for v in (1, 2, 3, 4)] + [video(99, fmt="long_video"), video(99, state="running"), video(99, state="not_fetched")]
    PF.in_context(xs)
    assert views_of(xs[0])["of"] == 4 and views_of(xs[0])["place"] is None and xs[5]["context"] == [] == xs[6]["context"]
    ties = [video(v) for v in (5, 5, 5, 1, 9)]
    PF.in_context(ties)
    assert [views_of(x)["place"] for x in ties] == [2, 2, 2, 5, 1]


# ---- a weak figure and its part ----------------------------------------------------------------------------------------
def of_a_group(first, *, fmt="short_video", cover=None, opening="Do you know where your money goes?", seconds=60.0):
    """The first of six comparable videos: (views, seconds watched). The others were seen 100 times and watched for 20 seconds."""
    xs = [video(first[0], watched=first[1], fmt=fmt, seconds=seconds), *(video(100, watched=20.0, fmt=fmt, seconds=60.0) for _ in range(5))]
    for x in xs:
        x.update(title="Three rules", version={"number": 2, "sha256": "a" * 64, "file_sha256": "f" * 64, "cover_sha256": cover, "opening": opening})
    PF.in_context(xs)
    return WP.weak(xs[0], account_id="acc", brand_id="b", days=7)


def test_a_weak_figure_names_the_part_of_its_version_and_one_test():
    w = of_a_group((100, 8.0))
    assert (w["part"], w["version"], w["version_sha256"], w["words"], w["file_sha256"]) == ("opening", 2, "a" * 64, "Do you know where your money goes?", "f" * 64)
    assert "8 seconds on average; the middle value of 6 comparable videos is 20" in w["text"] and "Why it is low is not known" in w["text"]
    assert (w["test"]["variable"], w["test"]["metric"], w["test"]["window_days"], w["test"]["pieces_per_version"]) == ("opening", w["metric"], 7, EX.FEWEST)
    assert (w["status"], w["applied"]) == ("PROPOSED", False) and "then it ends" in w["test_text"]
    w = of_a_group((40, 20.0))
    assert (w["part"], w["words"], w["file_sha256"], w["metric"]) == ("title", "Three rules", None, "views")
    w = of_a_group((40, 20.0), fmt="long_video", cover="c" * 64)
    assert (w["part"], w["words"], w["file_sha256"]) == ("picture", None, "c" * 64)
    assert of_a_group((40, 20.0), fmt="long_video")["part"] == "title"  # without a cover of its own there is nothing to compare
    assert of_a_group((40, 8.0))["part"] == "opening"  # both are weak: one test, not two


def test_what_is_not_weak_names_nothing():
    assert of_a_group((76, 16.0)) is None  # lower, but not far
    assert of_a_group((100, 8.0), seconds=9.0) is None  # the whole video is shorter than the middle: that is its length
    assert of_a_group((None, None)) is None  # not reported is not weak
    few = [video(v) for v in (1, 100, 100, 100)]
    PF.in_context(few)
    assert WP.weakest(few[0]) is None  # too few to compare with
    assert WP.weak({**video(1, state="running"), "context": []}, account_id="acc", brand_id="b", days=7) is None


# ---- differences ---------------------------------------------------------------------------------------------------------
def test_chance_is_not_shown_as_a_difference():
    assert PF.larger_than_chance([10, 11, 12, 13, 14], [1, 2, 3, 4, 5])
    assert not PF.larger_than_chance([1, 5, 3, 9, 7], [2, 4, 6, 8, 10]) and not PF.larger_than_chance([3] * 6, [3] * 6)
    assert not PF.larger_than_chance([1, 1, 1, 1, 100000], [2, 3, 4, 5, 6])  # one video that everybody saw decides nothing


def test_a_difference_is_a_question_with_its_numbers_and_never_a_cause():
    late = AT.replace(hour=19)
    xs = [video(100 + i, at=late) for i in range(5)] + [video(10 + i) for i in range(5)]
    (d,) = PF.differences(xs)
    assert (d["trait"], d["metric"], d["pieces_group"], d["pieces_others"]) == ("time", "views", 5, 5)
    assert {d["group"], d["others"]} == {"published in the evening", "published in the morning"} and {d["median_group"], d["median_others"]} == {102, 12}
    assert d["question"].endswith("?") and not any(w in d["question"].lower() for w in ("because", "better", "should", "leads to"))
    assert PF.differences(xs[1:]) == []  # four on one side are too few
    assert PF.differences([{**x, "metrics": {**x["metrics"], "views": None}} for x in xs]) == []


def test_a_difference_found_among_many_looks_is_said_to_be_weak():
    late = AT.replace(hour=19)
    xs = [video(100 + i, at=late) for i in range(5)] + [video(10 + i) for i in range(5)]
    (d,) = PF.differences(xs)
    assert d["confidence"] == "firm" and "cause is still open" in d["confidence_text"] and "chance" not in d
    chance = PF.by_chance([100, 101, 102, 103, 104], [10, 11, 12, 13, 14])
    assert 0.01 < chance < 0.02 and PF.by_chance([3] * 6, [3] * 6) == 1.0
    assert [PF.how_sure(chance, n)["confidence"] for n in (1, 4, 5)] == ["firm", "firm", "weak"]
    assert "one of 5 looks" in PF.how_sure(chance, 5)["confidence_text"]


# ---- stored figures --------------------------------------------------------------------------------------------------------
@pytest.fixture
def channel(env, admin_engine):  # noqa: F811
    """A connected channel with practice videos published ``days`` ago."""
    account = Y.channel(env, admin_engine, connect=True)
    first, _ = Y.rehearsal(env, admin_engine, account)
    assert env["s"].engine.execute(who("publisher"), first["job_id"])["state"] == "PUBLISHED"

    def add(days: int, **over) -> str:
        j, v = uuid.uuid4(), uuid.uuid4().hex[:11]
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            cols = c.execute(text("SELECT string_agg(quote_ident(column_name), ', ') FROM information_schema.columns WHERE table_name='publication_jobs'"
                                  " AND is_generated='NEVER' AND column_name NOT IN ('job_id', 'idempotency_key', 'billable_key', 'platform_ref', 'synthetic',"
                                  " 'receipt')")).scalar_one()
            c.execute(text(f"INSERT INTO publication_jobs (job_id, idempotency_key, billable_key, platform_ref, synthetic, receipt, {cols}) SELECT :j, :k, :b, :v,"
                           f" :s, receipt || CAST(:r AS jsonb), {cols} FROM publication_jobs WHERE job_id=:f"),
                      {"j": j, "k": f"k-{j}", "b": uuid.uuid4().hex * 2, "v": v, "f": first["job_id"], "s": over.get("synthetic", True),
                       "r": json.dumps(over.get("receipt", {}))})
            c.execute(text("INSERT INTO publication_job_events (tenant_id, brand_id, job_id, event, state, actor_id, detail, created_at) VALUES (:t, :b, :j,"
                           " 'published', 'PUBLISHED', 'm44rel-publisher', '{}', now() - make_interval(days => :d))"), {"t": T1, "b": R.B, "j": j, "d": days})
        return str(j)

    return {"account": account, "first": first["job_id"], "add": add, "of": PF.PiecePerformance(env["s"].youtube_analytics), "mock": env["mock"]}


def by_job(view):
    return {x["job_id"]: x for x in view["pieces"]}


def test_every_video_is_measured_over_its_own_first_days(channel):
    old, young = channel["add"](10), channel["add"](3)
    p, of, account = who("publisher"), channel["of"], channel["account"]
    v = of.view(p, account, 7)
    got = by_job(v)
    assert (got[old]["state"], got[young]["state"], got[channel["first"]]["state"]) == ("not_fetched", "running", "running") and v["waiting"] == 1
    assert got[old]["metrics"]["views"] is None and got[old]["context"] == [] and v["synthetic"] and not v["timezone_set"]
    channel["mock"].analytics_rows = {"views": 120, "averageViewDuration": 15}
    v = of.fetch(p, account, 7)
    x = by_job(v)[old]
    assert v["fetched"] == 1 and v["waiting"] == 0 and x["state"] == "measured"
    assert (x["metrics"]["views"], x["metrics"]["likes"]) == (120, None)  # not reported stays so
    days = (datetime.fromisoformat(x["period_end"]) - datetime.fromisoformat(x["period_start"])).days + 1
    assert days == 7 and x["period_start"] == x["published_at"][:10] and by_job(v)[young]["metrics"]["views"] is None
    assert of.fetch(p, account, 7)["fetched"] == 0  # nothing is asked for twice
    assert by_job(of.view(p, account, 28))[old]["state"] == "running"  # another number of days is another figure
    for days in (1, 0, 30):
        with pytest.raises(YouTubeError) as e:
            of.view(p, account, days)
        assert e.value.code == "VALIDATION_FAILED"


def test_the_proposed_test_is_a_plan_the_learning_center_takes(channel, admin_engine, db, settings):
    p, of, account, jobs = who("publisher"), channel["of"], channel["account"], [channel["add"](n) for n in range(10, 16)]
    channel["mock"].analytics_rows = {"views": 100, "averageViewDuration": 20}
    of.fetch(p, account, 7)
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE youtube_analytics_snapshots SET metrics = metrics || '{\"views\": 30}' WHERE video_id = (SELECT platform_ref FROM publication_jobs WHERE"
                       " job_id = :j)"), {"j": jobs[0]})
    def rows():
        with admin_engine.connect() as c:
            return c.execute(text("SELECT count(*) FROM brand_experiments WHERE account_id = :a"), {"a": account}).scalar()

    got = by_job(of.view(p, account, 7))
    assert [j for j, x in got.items() if x["weak"]] == [jobs[0]] and rows() == 0  # looking plans nothing
    w = got[jobs[0]]["weak"]
    assert w["part"] == "title" and w["words"] == got[jobs[0]]["title"] and "version" not in got[jobs[0]]
    assert all(x["weak"] is None for x in of.view(who("publisher", "client_viewer"), account, 7)["pieces"])
    try:
        plan = EX.Experiments(LearningCenter(db, settings)).create(who("publisher"), {**w["test"], "version_b": "The title is a question"})
        assert (plan["state"], plan["variable"], plan["pieces_per_version"], plan["account_id"]) == ("waiting_for_approval", "title", EX.FEWEST, account)
    finally:
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("DELETE FROM brand_experiments WHERE account_id = :a"), {"a": account})


def test_the_next_step_belongs_to_the_active_person_who_looks_after_the_channel(channel, admin_engine):
    account, actor = channel["account"], "m45pf-asha"

    def put(sql: str, **a) -> None:
        with admin_engine.begin() as c:
            c.execute(text(sql), {"t": T1, "a": account, "p": actor, "b": R.B, **a})

    look = lambda who_: channel["of"].view(who_, account, 7)["next_person"]  # noqa: E731
    put("UPDATE social_accounts SET owner_actor_id=NULL WHERE account_id=:a")
    assert look(who("publisher"))["actor_id"] is None and "Name the person" in look(who("publisher"))["text"]
    put("INSERT INTO client_team_members (tenant_id, actor_id, display_name, roles, brand_id, created_by, updated_by) VALUES (:t, :p, 'Asha',"
        " ARRAY['brand_editor'], :b, 'm45pf', 'm45pf')")
    try:
        put("UPDATE social_accounts SET owner_actor_id=:p WHERE account_id=:a")
        n = look(who("publisher"))
        assert (n["actor_id"], n["name"]) == (actor, "Asha") and n["text"].startswith("plans a comparison")
        put("UPDATE client_team_members SET status='disabled', version=version+1 WHERE tenant_id=:t AND actor_id=:p")
        assert look(who("publisher"))["actor_id"] is None  # who has left has no next step
    finally:
        put("UPDATE social_accounts SET owner_actor_id=NULL WHERE account_id=:a")
        with admin_engine.begin() as c:  # a member is never deleted; this one was made up for the test
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("DELETE FROM client_team_members WHERE tenant_id=:t AND actor_id=:p"), {"t": T1, "p": actor})


def test_a_corrected_answer_replaces_the_one_before(channel, env):  # noqa: F811
    job = channel["add"](10)
    channel["mock"].analytics_rows = {"views": 100}
    x = by_job(channel["of"].fetch(who("publisher"), channel["account"], 7))[job]
    channel["mock"].analytics_rows = {"views": 90}
    env["s"].youtube_analytics.ingest(who("publisher"), channel["account"], start=datetime.fromisoformat(x["period_start"]).date(),
                                      end=datetime.fromisoformat(x["period_end"]).date(), video_id=x["video_id"])
    assert by_job(channel["of"].view(who("publisher"), channel["account"], 7))[job]["metrics"]["views"] == 90


def test_an_answer_from_before_the_end_of_the_days_does_not_count(channel, admin_engine):
    job = channel["add"](10)
    channel["mock"].analytics_rows = {"views": 100}
    channel["of"].fetch(who("publisher"), channel["account"], 7)
    x = by_job(channel["of"].view(who("publisher"), channel["account"], 7))[job]
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE youtube_analytics_snapshots SET created_at = now() - interval '6 days' WHERE video_id=:v"), {"v": x["video_id"]})
    x = by_job(channel["of"].view(who("publisher"), channel["account"], 7))[job]
    assert x["state"] == "not_fetched" and x["metrics"]["views"] is None


def test_real_videos_are_never_mixed_with_practice_and_a_private_one_has_no_first_day(channel):
    practice, at = channel["add"](10), (datetime.now(timezone.utc) - timedelta(days=12)).isoformat()
    real = channel["add"](1, synthetic=False, receipt={"synthetic": False, "observed_at": at, "privacy_status": "public"})
    private = channel["add"](10, synthetic=False, receipt={"synthetic": False, "observed_at": at, "privacy_status": "private"})
    v = channel["of"].view(who("publisher"), channel["account"], 7)
    got = by_job(v)
    assert practice not in got and set(got) == {real, private} and not v["synthetic"]
    assert got[real]["period_start"] == at[:10] and got[real]["state"] == "not_fetched"  # the time the person saw it, not the time of the record
    assert got[private]["state"] == "private" and "not recorded" in got[private]["state_text"]


def test_another_client_or_brand_sees_nothing_and_a_reader_fetches_nothing(channel, http):  # noqa: F811
    from brain_nexus.tests import test_m39_wa_api as WA

    channel["add"](10)
    for scope in (Scope(tenant_id=R.OTHER, brand_id=None, property_id=None), Scope(tenant_id=T1, brand_id="brand-a1", property_id=None)):
        for call in (channel["of"].view, channel["of"].fetch):
            with pytest.raises(YouTubeError) as e:
                call(who("publisher", scope=scope), channel["account"], 7)
            assert e.value.status == 404
    url = f"/sandbox/v1/youtube/accounts/{channel['account']}/analytics/pieces"
    got = http.get(url, headers=WA.H_PUB, params={"days": 7})
    assert got.status_code == 200 and "local" not in got.json()["pieces"][0]
    assert http.get(url, headers=WA.H_PUB, params={"days": 5}).status_code == 422 and http.get(url).status_code == 401
    assert http.post(url, json={"days": 7}, headers=WA.H_T2).status_code in (403, 404)
