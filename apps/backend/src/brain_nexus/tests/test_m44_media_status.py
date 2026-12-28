"""Mission 44: what a piece of media is and whether it may be published: the derivation table (no database)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from brain_nexus.media import media_status as ms

NOW = datetime(2026, 12, 26, 9, 0, tzinfo=timezone.utc)
YES = {"decision": "GO", "approver_kind": ms.PUBLICATION_KIND, "approver_human": True, "approver_id": "anna", "same_words": True,
       "live": True, "at": NOW, "stored": NOW - timedelta(hours=1)}
PART = {"fixture": False, "ai": False, "no_receipt": False, "own": False, "part_missing": False}


@pytest.mark.parametrize("facts,origin", [
    ({}, "OWN_RENDER"), ({"ai": True}, "REAL_AI_GENERATED"), ({"own": True}, "UPLOADED"),
    ({"ai": True, "own": True}, "REAL_AI_GENERATED"), ({"fixture": True}, "TEST_FIXTURE"),
    ({"ai": True, "fixture": True}, "TEST_FIXTURE"), ({"ai": True, "no_receipt": True}, "UNKNOWN"),
    ({"part_missing": True}, "UNKNOWN"), ({"fixture": True, "part_missing": True, "no_receipt": True}, "TEST_FIXTURE")])
def test_origin_follows_the_recorded_parts(facts, origin):
    assert ms._origin({**PART, **facts}) == origin


@pytest.mark.parametrize("origin,more,code", [
    ("TEST_FIXTURE", {}, ms.FIXTURE), ("REAL_AI_GENERATED", {"development_test": True}, ms.TEST),
    ("REAL_AI_GENERATED", {"draft": True}, ms.DRAFT), ("OWN_RENDER", {"draft": True}, ms.DRAFT), ("UNKNOWN", {}, ms.UNKNOWN)])
def test_what_can_never_be_published_stays_so_even_with_a_perfect_approval(origin, more, code):
    s = ms.make(origin, approval=YES, **more)
    assert (s["release"], s["code"], s["approved_by"], s["approved_at"]) == ("NOT_APPROVED", code, None, None)
    assert s["reason"] == ms.WHY[code] and s["rehearsed"] is True


@pytest.mark.parametrize("origin", ["REAL_AI_GENERATED", "OWN_RENDER", "UPLOADED"])
def test_a_persons_approval_of_exactly_this_version_clears_it(origin):
    s = ms.make(origin, approval=YES)
    assert (s["release"], s["approved_by"], s["approved_at"]) == ("APPROVED_FOR_PUBLICATION", "anna", "2026-12-26T09:00:00.000Z")
    assert s["reason"] is s["code"] is None and s["rehearsed"] is False
    ms.MediaStatus.model_validate(s)


@pytest.mark.parametrize("change,part", [
    ({"decision": "PENDING"}, ms.WAITING), ({"decision": "NO_GO"}, ms.WAITING), ({"approver_kind": "SANDBOX_SYNTHETIC"}, ms.REHEARSED),
    ({"approver_human": False}, ms.REHEARSED), ({"same_words": False}, "words changed"), ({"live": False}, "expired"),
    ({"at": None}, "no longer covers"), ({"stored": NOW + timedelta(minutes=1)}, ms.CHANGED)])
def test_anything_less_is_not_approved_and_says_why(change, part):
    s = ms.make("REAL_AI_GENERATED", approval={**YES, **change})
    assert s["release"] == "NOT_APPROVED" and part in s["reason"] and s["approved_by"] is None


def test_several_files_have_the_strictest_origin_and_need_every_approval():
    ok, wait, fix = ms.make("REAL_AI_GENERATED", approval=YES), ms.make("OWN_RENDER"), ms.make("TEST_FIXTURE")
    assert ms.overall([ok, wait])["origin"] == "REAL_AI_GENERATED" and ms.overall([ok, wait])["release"] == "NOT_APPROVED"
    assert ms.overall([ok, ok])["release"] == "APPROVED_FOR_PUBLICATION"
    assert (ms.overall([ok, wait, fix])["origin"], ms.overall([ok, wait, fix])["code"]) == ("TEST_FIXTURE", ms.FIXTURE)
    assert ms.overall([ok, ms.make("UNKNOWN")])["origin"] == "UNKNOWN"
    assert ms.overall([None]) is None and ms.overall([]) is None


def test_the_name_of_a_downloaded_fixture_says_so_once():
    f = ms.make("TEST_FIXTURE")
    assert ms.file_name("a.mp4", f) == "TEST-FIXTURE_a.mp4" == ms.file_name("TEST-FIXTURE_a.mp4", f)
    assert ms.file_name("a.mp4", ms.make("REAL_AI_GENERATED")) == "a.mp4" == ms.file_name("a.mp4", None)
    assert ms.file_name("a.mp4", None, synthetic=True) == "TEST-FIXTURE_a.mp4"
