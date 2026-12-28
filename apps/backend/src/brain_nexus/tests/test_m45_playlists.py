"""Playlists of published videos (Mission 45, C059): kept, proposed and approved, active videos only. Over the API and the throwaway database; the
videos are rows written as if they had gone out. Nothing is asked of or made at YouTube."""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import text

from brain_nexus.publishing import playlists as P
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m45_conversions import B, B2, H, entry, http, waits_for_another  # noqa: F401 (fixture)
from brain_nexus.tests.test_m45_next_steps import wrong


def channel(admin_engine, *, brand=B, platform="youtube") -> str:
    acc = f"m45pl-{uuid.uuid4().hex[:8]}"
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO social_accounts (account_id, tenant_id, brand_id, platform, handle, display_name, created_by) VALUES (:a, :t, :b, :p, :a, 'A channel', 'test')"),
                  {"a": acc, "t": T1, "b": brand, "p": platform})
    return acc


def video(admin_engine, acc, title, *, real=True, brand=B, decision="GO", privacy=None, state="PUBLISHED", platform="youtube", ago=2) -> str:
    job, approval = str(uuid.uuid4()), str(uuid.uuid4())
    receipt = {"synthetic": not real, **({"privacy_status": privacy} if privacy else {})}
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        if decision:
            c.execute(text("INSERT INTO approvals (approval_id, tenant_id, brand_id, subject_ref, author_id, risk_class, level, decision, source, synthetic) VALUES (:a, :t, :b, 'm45pl', 'x',"
                           " 'standard', 'sandbox_review', :d, 'SYNTHETIC', :s)"), {"a": approval, "t": T1, "b": brand, "d": decision, "s": not real})
        c.execute(text(
            "INSERT INTO publication_jobs (job_id, tenant_id, brand_id, platform, account_id, idempotency_key, billable_key, request_sha256, asset_sha256, content_version, format, content,"
            " state, platform_ref, receipt, automated, synthetic, created_by, approval_id) VALUES (:j, :t, :b, :p, :a, :k, :h, :h, :h, 1, 'long', CAST(:c AS jsonb), :s, :ref, CAST(:r AS"
            " jsonb), false, :syn, 'm45pl', :ap)"),
            {"j": job, "t": T1, "b": brand, "p": platform, "a": acc, "k": f"m45pl-{job}", "h": uuid.uuid4().hex * 2, "c": json.dumps({"title": title}), "s": state, "ref": job[:8] + "abc",
             "r": json.dumps(receipt), "syn": not real, "ap": approval if decision else None})
        c.execute(text("INSERT INTO publication_job_events (tenant_id, brand_id, job_id, event, state, actor_id, created_at) VALUES (:t, :b, :j, 'published', :s, 'test',"
                       " now() - make_interval(days => :d))"), {"t": T1, "b": brand, "j": job, "s": state, "d": ago})
    return job


@pytest.fixture(autouse=True)
def nothing_left(admin_engine):
    yield
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM content_correction_items WHERE ref IN (SELECT job_id::text FROM publication_jobs WHERE created_by = 'm45pl')"))
        c.execute(text("DELETE FROM publication_job_events WHERE job_id IN (SELECT job_id FROM publication_jobs WHERE created_by = 'm45pl')"))
        c.execute(text("DELETE FROM publication_jobs WHERE created_by = 'm45pl'"))
        c.execute(text("DELETE FROM approvals WHERE subject_ref = 'm45pl'"))
        c.execute(text("DELETE FROM registry_reviews WHERE entry_id IN (SELECT entry_id FROM registry_entries WHERE registry = 'playlist')"))
        c.execute(text("DELETE FROM registry_entries WHERE registry = 'playlist'"))


def lists(http, name="ed", code=200, **params):  # noqa: F811
    r = http.get("/sandbox/v1/playlists", headers=H(name), params=params)
    assert r.status_code == code, r.text
    return r.json()


def one(http, key):  # noqa: F811
    return next((x for x in lists(http)["playlists"] if x["key"] == key), None)


def said(acc, videos, **kw):
    return {"title": "Position size for beginners", "about": "Four short lessons about how much to risk.", "account_id": acc, "videos": videos, **kw}


def set_approval(admin_engine, job, decision):
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE approvals SET decision = :d WHERE approval_id = (SELECT approval_id FROM publication_jobs WHERE job_id = :j)"), {"d": decision, "j": job})


def test_one_person_writes_it_another_one_approves_it(http, admin_engine):  # noqa: F811
    acc = channel(admin_engine)
    a, b = video(admin_engine, acc, "How to choose a position size"), video(admin_engine, acc, "What a stop is for")
    asked = entry(http, "playlist", "lessons", said(acc, [b, a]), approve=False)
    got = one(http, "lessons")
    assert (got["status"], got["in_force"], [v["job_id"] for v in got["videos"]]) == ("PENDING_REVIEW", False, [b, a])  # the order of the person
    waits_for_another(http, "playlists", asked["entry_id"])
    assert http.post(f"/sandbox/v1/registries/playlist/entries/{asked['entry_id']}/review", headers=H("ed"), json={"decision": "approve"}).status_code == 403
    r = http.post(f"/sandbox/v1/registries/playlist/entries/{asked['entry_id']}/review", headers=H("ap"), json={"decision": "approve"})
    assert r.status_code == 201, r.text
    got = one(http, "lessons")
    assert (got["status"], got["in_force"], got["active_videos"], got["practice"]) == ("ACTIVE", True, 2, False) and got["decided_by"] == "actor-m45c-ap"
    assert all(v["link"].startswith("https://www.youtube.com/watch?v=") for v in got["videos"])
    entry(http, "playlist", "lessons", action="REVOKE")
    assert one(http, "lessons") is None


def test_every_refusal(http, admin_engine):  # noqa: F811
    acc = channel(admin_engine)
    a, b = video(admin_engine, acc, "One"), video(admin_engine, acc, "Two")
    for bad in ({"title": "x"}, {"title": "<b>Lessons</b>"}, {"about": ""}, {"title": "Guaranteed profit in five lessons"}, {"videos": [a]}, {"videos": [a, a]}, {"videos": "all"},
                {"videos": [a, "not-an-id"]}, {"videos": [str(uuid.uuid4()) for _ in range(51)]}, {"account_id": ""}, {"colour": "red"}):
        wrong(http, "playlist", "lessons", said(acc, [a, b]) | bad, "VALIDATION_FAILED")
    wrong(http, "playlist", "My lessons", said(acc, [a, b]), "VALIDATION_FAILED")
    wrong(http, "playlist", "lessons", said("no-such-channel", [a, b]), "ACCOUNT_NOT_FOUND")
    other = video(admin_engine, channel(admin_engine), "On another channel")
    foreign = video(admin_engine, channel(admin_engine, brand=B2), "Of another brand", brand=B2)
    wa = channel(admin_engine, platform="whatsapp")
    for jobs in ([a, other], [a, foreign], [a, str(uuid.uuid4())]):
        wrong(http, "playlist", "lessons", said(acc, jobs), "VIDEO_NOT_ON_CHANNEL")
    posts = [video(admin_engine, wa, f"Post {i}", platform="whatsapp") for i in range(2)]
    wrong(http, "playlist", "lessons", said(wa, posts), "VIDEO_NOT_ON_CHANNEL")
    wrong(http, "playlist", "lessons", said(acc, [a, video(admin_engine, acc, "A rehearsal", real=False)]), "PRACTICE_AND_REAL")
    assert lists(http)["playlists"] == []


def test_only_active_videos_and_an_approval_that_stands(http, admin_engine):  # noqa: F811
    acc = channel(admin_engine)
    a, b = video(admin_engine, acc, "One"), video(admin_engine, acc, "Two")
    for title, kw in (("Rejected later", {"decision": "REJECTED"}), ("Never approved", {"decision": None})):
        assert title in wrong(http, "playlist", "lessons", said(acc, [a, video(admin_engine, acc, title, **kw)]), "VIDEO_NOT_ACTIVE")
    waiting = video(admin_engine, acc, "Not out yet", state="PENDING")
    wrong(http, "playlist", "lessons", said(acc, [a, waiting]), "VIDEO_NOT_ON_CHANNEL")
    asked = entry(http, "playlist", "lessons", said(acc, [a, b]), approve=False)
    set_approval(admin_engine, b, "REJECTED")  # between the writing and the check
    r = http.post(f"/sandbox/v1/registries/playlist/entries/{asked['entry_id']}/review", headers=H("ap"), json={"decision": "approve"})
    assert r.status_code == 409 and r.json()["error_code"] == "VIDEO_NOT_ACTIVE", r.text
    set_approval(admin_engine, b, "GO")
    c = video(admin_engine, acc, "Three")
    entry(http, "playlist", "lessons", said(acc, [a, b, c]))
    set_approval(admin_engine, b, "REJECTED")
    got = one(http, "lessons")
    assert got["in_force"] and got["active_videos"] == 2 and [v["active"] for v in got["videos"]] == [True, False, True]
    assert got["videos"][1]["why_not"] == P.APPROVAL_GONE and got["videos"][1]["link"] is None
    set_approval(admin_engine, c, "REJECTED")
    assert one(http, "lessons")["status"] == "ACTIVE" and one(http, "lessons")["in_force"] is False  # one video is no list


def test_a_taken_down_or_private_video_is_not_active(http, admin_engine):  # noqa: F811
    from brain_nexus.publishing.progress import private

    acc = channel(admin_engine)
    a, b, hidden = video(admin_engine, acc, "One"), video(admin_engine, acc, "Two"), video(admin_engine, acc, "Hidden", privacy="private")
    with admin_engine.connect() as c:
        assert private(c.execute(text("SELECT receipt FROM publication_jobs WHERE job_id = :j"), {"j": hidden}).scalar_one())
    assert "Hidden" in wrong(http, "playlist", "lessons", said(acc, [a, hidden]), "VIDEO_NOT_ACTIVE")
    entry(http, "playlist", "lessons", said(acc, [a, b]))
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("INSERT INTO content_correction_items (item_id, correction_id, tenant_id, brand_id, kind, ref, label, todo, state, done_by, done_at, note, observed_at, evidence)"
                       " VALUES (gen_random_uuid(), gen_random_uuid(), :t, :b, 'published', :j, 'Two', 'take_down', 'done', 'x', now(), 'seen gone', now(), 'picture of the page')"),
                  {"t": T1, "b": B, "j": b})
    got = one(http, "lessons")
    assert got["in_force"] is False and [x["active"] for x in got["videos"]] == [True, False] and got["videos"][1]["why_not"]


def test_proposals_are_hints_about_one_subject_and_store_nothing(http, admin_engine):  # noqa: F811
    acc = channel(admin_engine)
    old = video(admin_engine, acc, "Position size for a small account", ago=9)
    new = video(admin_engine, acc, "Position size in a small account, part two", ago=1)
    video(admin_engine, acc, "How candles are read")
    video(admin_engine, acc, "Position size for a small account, a rehearsal", real=False)
    s, = [x for x in lists(http)["suggestions"] if x["account_id"] == acc]
    assert s["videos"] == [old, new] and "position" in s["why"] and s["practice"] is False
    assert lists(http)["playlists"] == []
    entry(http, "playlist", "sizes", said(acc, s["videos"]), approve=False)
    assert [x for x in lists(http)["suggestions"] if x["account_id"] == acc] == []  # it is in a list, also in one that waits


def test_practice_stays_practice_and_a_brand_sees_its_own(http, admin_engine):  # noqa: F811
    acc = channel(admin_engine)
    entry(http, "playlist", "rehearsal", said(acc, [video(admin_engine, acc, f"Rehearsal {i}", real=False) for i in range(2)]))
    got = one(http, "rehearsal")
    assert got["practice"] and got["in_force"] and all(v["link"] is None for v in got["videos"])
    mine = lists(http, "ed2")
    assert mine["playlists"] == [] and acc not in {x["account_id"] for x in mine["accounts"]} | {v["account_id"] for v in mine["videos"]}
    lists(http, "ed2", code=403, brand_id=B)
