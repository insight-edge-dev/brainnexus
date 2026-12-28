"""Mission 46: a film that was stored after its run is shown on its piece, for reading only, and the reason is the recorded one (throwaway DB)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.core.authz import Principal
from brain_nexus.core.command_overview import CommandOverview
from brain_nexus.core.content_items import ContentCenter, ContentError, Facts, derive
from brain_nexus.core.contracts import Scope
from brain_nexus.core.plain_reasons import plain
from brain_nexus.tests.test_m45_command_overview import RUN

A, B, A1, A2, B1 = "tenant-m46-later-a", "tenant-m46-later-b", "brand-m46-later-a1", "brand-m46-later-a2", "brand-m46-later-b1"
NOW = datetime.now(timezone.utc)
FAILED = "REAL_PIECE_NOT_MADE: HTTP_500: the creative engine gave no answer"
LATE, OWN, NONE, WORDS = (uuid.uuid4() for _ in range(4))
FILM, COVER, OLD, OLD_COVER, WORK, GONE, OTHER, MINE = (f"{i:064x}" for i in range(0xA1, 0xA9))


def who(tenant: str, *roles: str, brand: str | None = None) -> Principal:
    return Principal(actor_id=f"person-of-{tenant}", roles=frozenset(roles or ("tenant_admin",)), human=True,
                     scope=Scope(tenant_id=tenant, brand_id=brand, property_id=None))


def run(e, pipeline: str, approval: str | None = None, media: list | None = None) -> dict:
    stages = [{"index": 14, "key": "video_composition", "name": "Video", "status": "PASS" if media else "BLOCKED", "reason": FAILED, "media": media or []}]
    return {"e": e, "t": A, "b": A1, "k": f"m46-{e}", "h": "0" * 64, "w": f"m46-{e}", "st": "COMPLETED",
            "o": json.dumps({"kind": "production_run_b9c", "pipeline": pipeline, "topic": "Leverage", "ai_mode": "real"}),
            "r": json.dumps({"run_status": "COMPLETED_WITH_HOLDS", "stages": stages, "state": {"title": "Leverage", "approval_id": approval}}),
            "at": NOW - timedelta(hours=5)}


def keep(c, sha: str, run_id, role: str, minutes_ago: float, *, tenant: str = A, brand: str = A1, ends_in: int = 30) -> None:
    c.execute(text(
        "INSERT INTO media_assets (asset_id, tenant_id, brand_id, sha256, backend, storage_key, mime_type, byte_size, label, source,"
        " license_status, synthetic, asset_role, provenance, rights_status, retention_days, expires_at, registered_by, registered_human,"
        " created_at) VALUES (:i, :t, :b, :s, 'local', :s, :m, 10, 'm46 file', 'sandbox_rendered', 'UNKNOWN', false, :role, CAST(:p AS jsonb),"
        " 'BLOCKED', 30, :x, 'x', true, :at)"),
        {"i": uuid.uuid4(), "t": tenant, "b": brand, "s": sha, "m": "video/mp4" if role == "video" else "image/png", "role": role,
         "p": json.dumps({"source": "sandbox_rendered", "derived_from": [f"ref:script:production-run:{run_id}"]}),
         "x": NOW + timedelta(days=ends_in), "at": NOW - timedelta(minutes=minutes_ago)})


@pytest.fixture(scope="module")
def center(db, settings, admin_engine):
    approval = str(uuid.uuid4())
    center = ContentCenter(db, settings)
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:a, 'Later one'), (:b, 'Later two')"), {"a": A, "b": B})
        c.execute(text("INSERT INTO brands VALUES (:x, :a, 'One'), (:y, :a, 'Two'), (:z, :b, 'Three')"), {"x": A1, "y": A2, "z": B1, "a": A, "b": B})
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("INSERT INTO approvals (approval_id, tenant_id, brand_id, author_id, subject_ref, risk_class, level, source, synthetic, decision, asset_sha256, revoked_reason,"
                       " revoked_by, revoked_at, content_version) VALUES (:i, :t, :b, 'm45-author', 'x', 'medium', 'L2', 'sandbox', true, 'REVOKED', :s, :why,"
                       " 'system:real-run', now(), 1)"), {"i": approval, "t": A, "b": A1, "s": "f" * 64, "why": FAILED})
        c.execute(text("SET LOCAL session_replication_role = origin"))
        c.execute(RUN, [run(LATE, "shorts", approval), run(NONE, "shorts"), run(WORDS, "whatsapp"),
                        run(OWN, "static", media=[{"asset_sha256": MINE, "mime_type": "image/png", "role": "static", "synthetic": True}])])
    assert center.list(who(A))["total"] == 4  # the index knows the pieces before the film is there
    with admin_engine.begin() as c:
        keep(c, OLD, LATE, "video", 90)
        keep(c, OLD_COVER, LATE, "thumbnail_9x16", 90)  # of the earlier making: not mixed with the newest film
        keep(c, FILM, LATE, "video", 10)
        keep(c, COVER, LATE, "thumbnail", 9)
        keep(c, WORK, LATE, "video_joined", 10)       # a working file
        keep(c, GONE, NONE, "video", 10, ends_in=-1)  # its time is over
        keep(c, OTHER, OWN, "static", 5)              # that run has a file of its own, the one its approval is about
        keep(c, OTHER, LATE, "video", 1, brand=A2)    # another brand and another client name the same run
        keep(c, OTHER, LATE, "video", 1, tenant=B, brand=B1)
    return center


def test_the_film_that_was_stored_later_is_on_the_piece(center):
    d = center.get(who(A), f"pr-{LATE}")
    assert {a["sha256"]: a["role"] for a in d["assets"]} == {FILM: "video", COVER: "thumbnail"}
    assert (d["asset_count"], d["media_kind"], d["thumbnail_sha256"], d["versions"][0]["asset_count"]) == (2, "video", COVER, 2)
    assert d["media_status"]["origin"] not in (None, "TEST_FIXTURE") and d["media_status"]["release"] == "NOT_APPROVED"
    got = center.media_asset(who(A), f"pr-{LATE}", FILM)
    assert (got["asset"]["sha256"], got["brand_id"]) == (FILM, A1)


def test_nothing_becomes_approvable_and_the_reason_is_the_recorded_one(center):
    d = center.get(who(A, "tenant_admin", "sandbox_approver"), f"pr-{LATE}")
    assert (d["status"], d["approval_decision"], d["may_decide"], d["actions"]["approve"]["allowed"]) == ("revision_required", "REVOKED", False, False)
    assert d["reason_text"].startswith("The real media could not be made") and "nobody has approved them" in d["reason_text"]
    assert "policy" not in d["reason_text"] and "HTTP" not in d["reason_text"]


def test_other_files_stay_away(center):
    assert [a["sha256"] for a in center.get(who(A), f"pr-{OWN}")["assets"]] == [MINE]
    assert center.get(who(A), f"pr-{NONE}")["assets"] == []
    for sha in (OLD, OLD_COVER, WORK, OTHER):
        with pytest.raises(ContentError) as e:
            center.media_asset(who(A), f"pr-{LATE}", sha)
        assert e.value.status == 404
    with pytest.raises(ContentError) as e:
        center.media_asset(who(B), f"pr-{LATE}", FILM)
    assert e.value.status == 404


def test_the_index_learns_of_the_film_and_only_a_piece_that_is_fine_counts_as_fine(center, admin_engine):
    origin = {i["content_id"]: (i["media_status"] or {}).get("origin") for i in center.list(who(A))["items"]}
    assert origin[f"pr-{LATE}"] and origin[f"pr-{NONE}"] is None
    made = center.overview(who(A))["by_origin"]
    assert made["no_media"] == 2  # the words alone and the film that never came
    h = lambda: CommandOverview(center).read(who(A), days=7)["health"]  # noqa: E731
    assert (h()["good"], h()["ended"]) == (0, 4)  # withdrawn or on hold is no good end
    with admin_engine.begin() as c:
        c.execute(text("UPDATE content_index SET status = 'awaiting_approval' WHERE tenant_id = :t AND content_id = ANY(:c)"),
                  {"t": A, "c": [f"pr-{NONE}", f"pr-{WORDS}"]})
    assert (h()["good"], h()["ended"]) == (1, 4)  # the post of words alone; a film without a file is not finished


@pytest.mark.parametrize("why, later, says", [
    (FAILED, False, "The real media could not be made when this version was produced, so its approval was withdrawn."),
    ("policy v3: a word is not allowed", False, "The approval was revoked by a brand policy change"),
    ("LANGUAGE_NOT_HONOURED: 3 text(s) are not in the requested language", False, "The approval was withdrawn. 3 text(s) are not in the requested language"),
    (None, False, "The approval was withdrawn."),
])
def test_a_withdrawn_approval_names_its_own_reason(why, later, says):
    status, reason, action = derive(Facts(has_run=True, approval="REVOKED", withdrawn=why, made_later=later))
    assert (status, plain(status, reason, action)) == ("revision_required", (says, "ask for a new version"))
