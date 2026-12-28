"""WhatsApp jobs for a carousel and for a text-only piece (Mission 45, PROPOSED): the same approval, release and package as an
update with one file. Records of the throwaway database only; nothing is sent."""

from __future__ import annotations

import hashlib
import io
import json
import uuid
import zipfile
from datetime import datetime, timezone

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain.production_script import piece_sha, text_of
from brain_nexus.publishing.engine.service import EngineError
from brain_nexus.publishing.platforms import formats
from brain_nexus.tests import test_m39_wa_api as WA
from brain_nexus.tests import test_m44_from_approved as F
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests.test_m44_manual_release import clean, env, http, who  # noqa: F401 (fixtures)

WORDS_ONLY = {"files": 0, "state": {"text_only": True}}


def change(admin_engine, job: str, content: dict) -> None:
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE publication_jobs SET content = content || CAST(:c AS jsonb) WHERE job_id=:j"),
                  {"c": json.dumps(content), "j": job})


def published(env, job: str) -> dict:  # noqa: F811
    rid = R.upto(env, job, "PLACED")
    sha = env["s"].engine.get(who("publisher"), job)["asset_sha256"]
    return env["rel"].receipt(who("publisher"), rid, placement_url=f"{R.CHANNEL}/{uuid.uuid4().int % 10**9}", asset_sha256=sha,
                              observed_at=datetime.now(timezone.utc), note="seen in the channel")


def test_a_carousel_keeps_its_pictures_in_order_through_job_package_and_release(env, http, admin_engine):  # noqa: F811
    aid, account, s, data = F.piece(env, admin_engine, files=4)
    order = [hashlib.sha256(d).hexdigest() for d in data]
    job = F.plan(env, aid, account)[1]
    assert (job["content"]["media_type"], job["content"]["media_sha256s"]) == ("album", order)
    assert job["asset_sha256"] == piece_sha(s["sha256"], order) and "media_sha256" not in job["content"]
    p = http.get(f"{WA.W}/jobs/{job['job_id']}/package", headers=WA.H_PUB).json()
    assert [f["sha256"] for f in p["files"]] == order and p["file"] is None and p["files"][0]["name"].startswith("01-")
    z = zipfile.ZipFile(io.BytesIO(http.get(f"{WA.W}/jobs/{job['job_id']}/package/download", headers=WA.H_PUB).content))
    assert [z.read(f["name"]) for f in p["files"]] == data and z.read("text.txt") == text_of(s).encode()
    assert env["s"].engine.execute(who("second"), job["job_id"])["last_code"] == "WAITS_FOR_RELEASE"  # never a rehearsal
    done = published(env, job["job_id"])
    assert done["outcome"] == "PUBLISHED" and env["s"].engine.get(who("publisher"), job["job_id"])["synthetic"] is False
    F.refused(env, "DUPLICATE_PUBLICATION", aid, account)


@pytest.mark.parametrize("how", ["order", "missing", "other", "text"])
def test_another_order_file_or_text_is_refused(env, admin_engine, how):  # noqa: F811
    aid, account, _, data = F.piece(env, admin_engine, files=3)
    job = F.plan(env, aid, account)[1]
    a, b, c = job["content"]["media_sha256s"]
    change(admin_engine, job["job_id"], {"order": {"media_sha256s": [b, a, c]}, "missing": {"media_sha256s": [a, b]},
                                         "other": {"media_sha256s": [a, b, "7" * 64]}, "text": {"text": "Other"}}[how])
    R.refused(env["rel"].request, "CONTENT_CHANGED", who("publisher"), job["job_id"], channel_url=R.CHANNEL, reason="why")


def test_every_picture_needs_its_rights(env, admin_engine):  # noqa: F811
    aid, account, _, _ = F.piece(env, admin_engine, files=2, cleared=False)
    job = F.plan(env, aid, account)[1]["job_id"]
    R.refused(env["rel"].request, "RIGHTS_NOT_CLEARED", who("publisher"), job, channel_url=R.CHANNEL, reason="why")


def test_an_album_exists_only_for_an_approved_piece(env, admin_engine):  # noqa: F811
    account = WA._wa_account(admin_engine, f"m45wa-{uuid.uuid4().hex[:8]}", brand=R.B, prop=R.PROP)
    aid, _, s, data = F.piece(env, admin_engine, files=2)
    ask = {"idempotency_key": f"k-{uuid.uuid4()}", "account_id": account, "fmt": "channel_update", "asset_sha256": "a" * 64}
    pics = [hashlib.sha256(d).hexdigest() for d in data]
    for content, approval, code in (({"text": "x", "media_type": "album", "media_sha256s": pics}, None, "APPROVAL_REQUIRED"),
                                    ({"text": "x", "media_type": "album", "media_sha256s": pics}, aid, "CONTENT_CHANGED"),
                                    ({"text": "x", "media_type": "album", "media_sha256s": pics[:1]}, aid, "FORMAT_INVALID"),
                                    ({"text": "x", "media_type": "album", "media_sha256s": pics[:1] * 2}, aid, "FORMAT_INVALID"),
                                    ({"text": "x", "media_type": "image", "media_sha256": pics[0], "media_sha256s": pics}, aid, "FORMAT_INVALID")):
        with pytest.raises(EngineError) as e:
            env["s"].engine.submit(who("publisher"), **ask, content=content, approval_id=approval)
        assert e.value.code == code


def test_a_text_only_piece_goes_the_same_way(env, http, admin_engine):  # noqa: F811
    aid, account, s, _ = F.piece(env, admin_engine, **WORDS_ONLY)
    job = F.plan(env, aid, account)[1]
    assert job["content"] == {"text": text_of(s), "media_type": "none"} and job["asset_sha256"] == piece_sha(s["sha256"], [])
    p = http.get(f"{WA.W}/jobs/{job['job_id']}/package", headers=WA.H_PUB).json()
    assert p["files"] == [] and p["text"] == text_of(s)
    R.upto(env, job["job_id"], "PLACED")
    assert "Attach nothing: this update is text only." in env["rel"].package(who("publisher"), job["job_id"])[0]["steps"]


@pytest.mark.parametrize(("make", "code"), [
    ({**WORDS_ONLY, "words_kind": "deterministic"}, "ORIGIN_NOT_RECORDED"), ({**WORDS_ONLY, "kind": "SANDBOX_SYNTHETIC"}, "REHEARSAL_APPROVAL"),
    ({**WORDS_ONLY, "decision": "PENDING"}, "APPROVAL_NOT_GO"), ({**WORDS_ONLY, "approved_sha": "9" * 64}, "OTHER_WORDS"),
    ({"files": 0, "state": {"text_only": "yes"}}, "ORIGIN_NOT_RECORDED")])
def test_a_text_only_piece_without_its_records_is_refused(env, admin_engine, make, code):  # noqa: F811
    aid, account, *_ = F.piece(env, admin_engine, **make)
    F.refused(env, code, aid, account)


def test_the_words_of_a_text_only_job_cannot_change_and_no_poll_is_added(env, admin_engine):  # noqa: F811
    for content, code in (({"text": "Other"}, "CONTENT_CHANGED"),
                          ({"media_type": "poll", "poll_question": "Yes?", "poll_options": ["a", "b"]}, "ASSET_HASH_MISMATCH")):
        aid, account, *_ = F.piece(env, admin_engine, **WORDS_ONLY)
        job = F.plan(env, aid, account)[1]["job_id"]
        change(admin_engine, job, content)
        R.refused(env["rel"].request, code, who("publisher"), job, channel_url=R.CHANNEL, reason="why")


def test_the_format_check_names_the_mistake():
    u = formats.WhatsAppUpdate(text="x", media_type="none", media_sha256s=["a" * 64])
    assert [i.code for i in formats.validate_whatsapp(u).issues if i.severity == "error"] == ["ALBUM_FILES"]
