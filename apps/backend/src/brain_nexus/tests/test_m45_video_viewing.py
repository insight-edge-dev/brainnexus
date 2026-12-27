"""Mission 45 (C062): where the viewers of a video came from and how far they watched, against the stand-in for Google in the throwaway database.
No figure here is a real one."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.contracts import Scope
from brain_nexus.publishing.youtube import viewing as V
from brain_nexus.publishing.youtube.connections import YouTubeError
from brain_nexus.tests import test_m39_wa_api as WA
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m44_manual_release import clean, http, who  # noqa: F401 (fixtures)
from brain_nexus.tests.test_m44_manual_release import env as release_env  # noqa: F401 (fixture)
from brain_nexus.tests.test_m44_youtube_from_approved import env, quick  # noqa: F401 (fixtures)
from brain_nexus.tests.test_m45_piece_performance import channel  # noqa: F401 (fixture)

TRAFFIC, RETENTION = "insightTrafficSourceType", "elapsedVideoTimeRatio"


def came(**views):
    return [{TRAFFIC: k, "views": v, "estimatedMinutesWatched": v / 4} for k, v in views.items()]


def far(*values):
    return [{RETENTION: (i + 1) / len(values), "audienceWatchRatio": v} for i, v in enumerate(values)]


def test_an_answer_is_read_by_its_columns_and_what_is_missing_stays_missing():
    body = {"columnHeaders": [{"name": "views"}, {"name": TRAFFIC}], "rows": [[7, "YT_SEARCH"], [None, "SHORTS"], ["nan", "PLAYLIST"], [1], "x", [3, 4]]}
    assert [(x["at"], x["views"], x["engaged_views"]) for x in V.rows_of(body, "traffic")] == [("YT_SEARCH", 7.0, None), ("SHORTS", None, None), ("PLAYLIST", None, None)]
    assert V.rows_of({"columnHeaders": [{"name": "views"}], "rows": [[7]]}, "traffic") == [] == V.rows_of({}, "retention")
    out = V.rows_of({"columnHeaders": [{"name": RETENTION}, {"name": "audienceWatchRatio"}], "rows": [[0.5, 1.2], [0, 1], [1.5, 1]]}, "retention")
    assert [(x["at"], x["watching"], x["beside_others"]) for x in out] == [(0.5, 1.2, None)]  # above 1: watched again


def test_a_share_is_compared_only_with_enough_videos_and_asks_instead_of_explaining():
    assert V.shares([{"at": "A", "views": None}]) == {} == V.shares([{"at": "A", "views": 0}])
    mine = V.shares([{"at": "YT_SEARCH", "views": 80}, {"at": "SHORTS", "views": 20}, {"at": "PLAYLIST", "views": None}])
    assert mine == {"YT_SEARCH": 0.8, "SHORTS": 0.2}
    usual = [{"YT_SEARCH": 0.1 + i / 100, "SHORTS": 0.9 - i / 100} for i in range(5)]
    assert V.beside(mine, usual[:4]) == ({}, None) and V.beside({}, usual) == ({}, None)
    middle, ask = V.beside(mine, usual)
    assert round(middle["YT_SEARCH"], 2) == 0.12 and ask["more"] is not None and "Did its subject" in ask["text"] and "because" not in ask["text"]
    assert V.beside({"YT_SEARCH": 0.12, "SHORTS": 0.88}, usual)[1] is None


def test_both_answers_are_stored_and_the_newest_one_counts(channel, admin_engine):  # noqa: F811
    job, p, acc, of = channel["add"](10), who("publisher"), channel["account"], V.Viewing(channel["of"].analytics)
    v = of.view(p, acc, job, 7)
    assert (v["traffic"]["state"], v["retention"]["state"], v["traffic"]["sources"]) == ("not_fetched", "not_fetched", [])
    v = of.fetch(p, acc, job, 7)
    assert (v["traffic"]["state"], v["retention"]["state"], v["traffic"]["sources"]) == ("not_reported", "not_reported", [])  # asked, and no answer: not zero
    channel["mock"].viewing_rows = {TRAFFIC: came(YT_SEARCH=30, SHORTS=90, NEW_SOURCE=0), RETENTION: far(1.1, 0.6, 0.4)}
    v = of.fetch(p, acc, job, 7)
    assert [(x["source"], x["views"], x["engaged_views"], x["share"], x["middle_share"]) for x in v["traffic"]["sources"]] == [
        ("SHORTS", 90, None, 0.75, None), ("YT_SEARCH", 30, None, 0.25, None), ("NEW_SOURCE", 0, None, 0.0, None)]
    assert v["traffic"]["sources"][1]["label"] == "YouTube search" and v["traffic"]["sources"][2]["label"] == "NEW_SOURCE"
    assert [x["watching"] for x in v["retention"]["points"]] == [1.1, 0.6, 0.4] and v["synthetic"] and v["traffic"]["missing"] == 5 and v["traffic"]["question"] is None
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM youtube_video_viewing WHERE account_id=:a"), {"a": acc}).scalar() == 4  # nothing is overwritten
    with pytest.raises(DBAPIError), admin_engine.begin() as c:
        c.execute(text("DELETE FROM youtube_video_viewing WHERE account_id=:a"), {"a": acc})
    assert of.view(p, acc, job, 7)["traffic"]["sources"] == v["traffic"]["sources"]


def test_a_video_is_compared_with_the_same_format_only(channel, admin_engine):  # noqa: F811
    p, acc, of, mock = who("publisher"), channel["account"], V.Viewing(channel["of"].analytics), channel["mock"]
    mock.viewing_rows = {TRAFFIC: came(YT_SEARCH=10, SHORTS=90), RETENTION: far(1, 0.5)}
    jobs = [channel["add"](10 + i) for i in range(5)]
    for j in jobs:
        of.fetch(p, acc, j, 7)
    mock.viewing_rows = {TRAFFIC: came(YT_SEARCH=70, SHORTS=30)}
    own = channel["add"](20)
    t = of.fetch(p, acc, own, 7)["traffic"]
    assert t["compared_with"] == 5 and {x["source"]: x["middle_share"] for x in t["sources"]} == {"YT_SEARCH": 0.1, "SHORTS": 0.9} and t["question"]
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE publication_jobs SET format='long_video' WHERE job_id::text=:j"), {"j": own})
    t = of.view(p, acc, own, 7)["traffic"]
    assert t["compared_with"] == 0 and t["missing"] == 5 and t["question"] is None


def test_every_refusal_stores_nothing(channel, http, admin_engine, monkeypatch):  # noqa: F811
    old, young, p, acc, of = channel["add"](10), channel["add"](3), who("publisher"), channel["account"], V.Viewing(channel["of"].analytics)

    def no(code, *a, call=of.fetch, by=p):
        with pytest.raises(YouTubeError) as e:
            call(by, *a)
        assert e.value.code == code, e.value.code

    no("DAYS_NOT_OVER", acc, young, 7)
    no("VALIDATION_FAILED", acc, old, 9)
    for call in (of.view, of.fetch):
        no("VIDEO_NOT_FOUND", acc, "00000000-0000-0000-0000-000000000000", 7, call=call)
        for scope in (Scope(tenant_id=R.OTHER, brand_id=None, property_id=None), Scope(tenant_id=T1, brand_id="brand-a1", property_id=None)):
            with pytest.raises(YouTubeError) as e:
                call(who("publisher", scope=scope), acc, old, 7)
            assert e.value.status == 404
    real = channel["mock"]._analytics
    channel["mock"].viewing_rows = {TRAFFIC: came(SHORTS=5)}
    monkeypatch.setattr(channel["mock"], "_analytics", lambda who_, q: real(who_, q) if q["dimensions"] == TRAFFIC else channel["mock"]._err(403, "quotaExceeded"))
    with pytest.raises(YouTubeError):
        of.fetch(p, acc, old, 7)  # the second question was refused: the first answer is not stored either
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM youtube_video_viewing WHERE account_id=:a"), {"a": acc}).scalar() == 0
    url = f"/sandbox/v1/youtube/accounts/{acc}/analytics/viewing"
    assert http.get(url, params={"job_id": old}).status_code == 401
    assert http.get(url, headers=WA.H_PUB, params={"job_id": old}).json()["traffic"]["state"] == "not_fetched"
    assert http.post(url, json={"job_id": old}, headers=WA.H_T2).status_code in (403, 404)
    assert http.post(url, json={"job_id": "x"}, headers=WA.H_PUB).status_code == 422
