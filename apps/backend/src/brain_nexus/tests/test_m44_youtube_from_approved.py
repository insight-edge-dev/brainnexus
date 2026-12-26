"""From an approved piece to its YouTube job (Mission 44, PROPOSED): exactly the approved words and files, a rehearsal that never
uses up a real piece, a cover that waits for YouTube, and facts read from the files.

The pieces have the shape of a real production run and exist only in the throwaway database. Google is the mock in memory;
every receipt is synthetic and nothing leaves this computer.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import struct
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain.production_script import MADE_WITH_AI, description
from brain_nexus.publishing.engine.factory import build_services
from brain_nexus.publishing.engine.service import EngineError
from brain_nexus.publishing.youtube import from_approved as YA
from brain_nexus.publishing.youtube.config import load_youtube_config
from brain_nexus.publishing.youtube.connections import ANALYTICS_SCOPE
from brain_nexus.publishing.youtube.mock_transport import MockGoogleTransport
from brain_nexus.tests import test_m44_from_approved as F
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m39_yt_api import CFG, REDIRECT, WITH_CAPTIONS, _account
from brain_nexus.tests.test_m44_manual_release import clean, who  # noqa: F401 (fixture)
from brain_nexus.tests.test_m44_manual_release import env as release_env  # noqa: F401 (fixture)

B, PROP = R.B, R.PROP
SRT = b"1\n00:00:00,000 --> 00:00:02,000\nWrite it down. %s\n"
DECIDED = {"self_declared_made_for_kids": False, "contains_synthetic_media": True, "paid_promotion": False}


def box(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I4s", len(body) + 8, kind) + body


def mp4(w: int = 1080, h: int = 1920, seconds: float = 40) -> bytes:
    """The headers of an MP4 with one video track; the picture data are random bytes."""
    mvhd = box(b"mvhd", bytes(12) + struct.pack(">II", 1000, int(seconds * 1000)) + bytes(80))
    tkhd = box(b"tkhd", bytes(76) + struct.pack(">II", w << 16, h << 16))
    hdlr = box(b"hdlr", bytes(8) + b"vide" + bytes(13))
    return box(b"ftyp", b"isom" + bytes(4)) + box(b"moov", mvhd + box(b"trak", tkhd + box(b"mdia", hdlr))) + box(b"mdat", os.urandom(900))


def jpeg(w: int = 1080, h: int = 1920) -> bytes:
    return b"\xff\xd8\xff\xc0\x00\x11\x08" + struct.pack(">HH", h, w) + os.urandom(300)


@pytest.fixture(scope="module")
def env(release_env, db, settings):  # noqa: F811
    mock = MockGoogleTransport()
    s = build_services(db, replace(settings, env="staging"), assets=release_env["assets"], transport=mock,
                       config=load_youtube_config(CFG.get))
    return {**release_env, "s": s, "mock": mock}


@pytest.fixture(autouse=True)
def quick(env):
    env["mock"].processing_polls_before_done = 1
    yield
    env["mock"].processing_polls_before_done = 1


def channel(env, admin_engine, *, connect=False) -> str:
    aid, yt = _account(admin_engine, f"m44yt-{uuid.uuid4().hex[:8]}", brand=B, prop=PROP), env["s"].youtube
    if connect:
        st = yt.start(who("publisher"), aid, redirect_uri=None, scopes=None)
        code = env["mock"].authorize(code_challenge=st["code_challenge"], scopes=[*WITH_CAPTIONS, ANALYTICS_SCOPE], seed=aid)
        yt.callback(who("publisher"), state=st["state"], code=code, error=None, redirect_uri=REDIRECT)
    return aid


def side(env, admin_engine, data: bytes, mime: str, *, youtube=True, **kw) -> str:
    """A cover or caption file of the run, with its own rights decision."""
    sha = R._file(admin_engine, **{"synthetic": False, "source": "provider_generated", "cleared": True,
                                   "sha": env["assets"].add(data), "mime": mime,
                                   "prov": {"provider_id": "openai", "request_id": "req-2"}, **kw})
    if youtube:
        rights(admin_engine, sha)
    return sha


def rights(admin_engine, sha: str) -> None:
    with admin_engine.begin() as c:
        c.execute(text(
            "INSERT INTO media_rights_decisions (decision_id, asset_id, tenant_id, brand_id, sha256, decision, uses, evidence_ref,"
            " licensor, reason, decided_by, actor_human) SELECT gen_random_uuid(), asset_id, tenant_id, brand_id, sha256, 'CLEARED',"
            " '{youtube,whatsapp}', 'vault:rights/2', 'the client', 'own', 'm44rel-approver', true FROM media_assets"
            " WHERE tenant_id=:t AND brand_id=:b AND sha256=:s"), {"t": T1, "b": B, "s": sha})


def made(env, admin_engine, *, video=None, cleared=True, **kw):
    """(approval id, script, hash of the video)"""
    data = video or mp4()
    aid, _, s, _ = F.piece(env, admin_engine, data=data, mime="video/mp4", **kw)
    sha = hashlib.sha256(data).hexdigest()
    if cleared:
        rights(admin_engine, sha)
    return aid, s, sha


def plan(env, aid, account, key=None, **decided):
    return YA.plan(env["s"].engine, who("publisher"), approval_id=aid, account_id=account, decisions={**DECIDED, **decided},
                   idempotency_key=key or f"k-{uuid.uuid4()}")


def code_of(fn, *a, **kw) -> str:
    with pytest.raises(EngineError) as e:
        fn(*a, **kw)
    return e.value.code


def approved_sha(admin_engine, aid: str) -> str:
    with admin_engine.connect() as c:
        return c.execute(text("SELECT asset_sha256 FROM approvals WHERE approval_id=:a"), {"a": aid}).scalar_one()


def rehearsal(env, admin_engine, account, *, also=(), submit=None, **content):
    """A job for a piece that was approved in the rehearsal only: the mock may deliver it."""
    aid, s, video = made(env, admin_engine, kind="SANDBOX_SYNTHETIC", also=also)
    body = {**DECIDED, "format": "short_video", "title": s["title"], "description": description(s, []), "media_sha256": video,
            "privacy_status": "private", **content}
    return env["s"].engine.submit(who("publisher"), idempotency_key=f"k-{uuid.uuid4()}", account_id=account, fmt="short_video",
                                  asset_sha256=approved_sha(admin_engine, aid), content={**body, **(submit or {})},
                                  approval_id=aid)[1], video


# ---- gap 1: the job ------------------------------------------------------------------------------------------------------
def test_the_job_is_exactly_the_approved_piece(env, admin_engine):  # noqa: F811
    cover, srt = side(env, admin_engine, jpeg(), "image/jpeg"), side(env, admin_engine, SRT % b"a", "application/x-subrip")
    aid, s, video = made(env, admin_engine, also=(cover, srt))
    account = channel(env, admin_engine)
    new, job = plan(env, aid, account, key="k-same-key-yt", thumbnail_sha256=cover, captions_sha256=srt)
    c = job["content"]
    assert new and job["state"] == "PENDING" and job["asset_sha256"] == approved_sha(admin_engine, aid) != video
    assert (c["media_sha256"], c["title"], c["tags"], c["privacy_status"]) == (video, s["title"], [], "private")
    assert c["description"] == description(s, []) and c["description"].endswith(MADE_WITH_AI["en"]) and s["notice"] in c["description"]
    assert (job["format"], c["width"], c["height"], c["duration_seconds"], c["mime_type"], c["thumbnail_mime"]) == (
        "short_video", 1080, 1920, 40.0, "video/mp4", "image/jpeg")
    assert c["file_size_bytes"] == len(env["assets"].get(T1, B, video)) and c["captions_language"] == "en"
    assert plan(env, aid, account, key="k-same-key-yt", thumbnail_sha256=cover, captions_sha256=srt)[1]["job_id"] == job["job_id"]
    assert code_of(plan, env, aid, account) == "DUPLICATE_PUBLICATION"


def test_a_wide_or_long_video_is_not_a_short(env, admin_engine):  # noqa: F811
    for video in (mp4(1920, 1080), mp4(1080, 1920, 181)):
        aid, *_ = made(env, admin_engine, video=video)
        assert plan(env, aid, channel(env, admin_engine))[1]["format"] == "long_video"


@pytest.mark.parametrize(("make", "decided", "code"), [
    ({"kind": "SANDBOX_SYNTHETIC"}, {}, "REHEARSAL_APPROVAL"),
    ({"decision": "PENDING"}, {}, "APPROVAL_NOT_GO"),
    ({"approved_sha": "9" * 64}, {}, "OTHER_WORDS"),
    ({"words_kind": "deterministic"}, {}, "SAMPLE_WORDS"),
    ({"late": True}, {}, "NOT_APPROVED_FOR_PUBLICATION"),
    ({"cleared": False}, {}, "RIGHTS_NOT_CLEARED"),
    ({"video": b"\x89PNG no video"}, {}, "FILE_NOT_MEASURED"),
    ({}, {"contains_synthetic_media": False}, "SYNTHETIC_MEDIA_NOT_DECLARED"),
    ({}, {"self_declared_made_for_kids": None}, "DECISION_MISSING"),
    ({}, {"title": "Another title"}, "DECISION_MISSING"),
    ({}, {"duration_seconds": 10}, "DECISION_MISSING"),
])
def test_what_is_not_exactly_approved_or_decided_is_refused(env, admin_engine, make, decided, code):  # noqa: F811
    aid, *_ = made(env, admin_engine, **make)
    before = F.jobs(admin_engine)
    assert code_of(plan, env, aid, channel(env, admin_engine), **decided) == code
    assert F.jobs(admin_engine) == before


def test_a_job_with_other_words_or_another_file_is_refused_on_every_way(env, admin_engine):  # noqa: F811
    account, other = channel(env, admin_engine, connect=True), env["assets"].add(mp4())
    for change in ({"media_sha256": other}, {"title": "Other"}, {"description": "Other"}, {"tags": ["new"]}):
        assert code_of(rehearsal, env, admin_engine, account, submit=change) == "CONTENT_CHANGED"
    job, _ = rehearsal(env, admin_engine, account)  # changed behind the engine's back after it was accepted
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE publication_jobs SET content = content || CAST(:c AS jsonb) WHERE job_id=:j"),
                  {"c": json.dumps({"media_sha256": other}), "j": job["job_id"]})
    before = env["mock"].inserted
    got = env["s"].engine.execute(who("second"), job["job_id"])
    assert (got["state"], got["last_code"], env["mock"].inserted) == ("HELD", "CONTENT_CHANGED", before)


# ---- gap 4: a rehearsal never uses up a real piece --------------------------------------------------------------------------
def test_a_mock_run_never_uses_a_real_piece(env, admin_engine):  # noqa: F811
    aid, _, video = made(env, admin_engine)
    account, before = channel(env, admin_engine, connect=True), env["mock"].inserted
    job = plan(env, aid, account)[1]["job_id"]
    got = env["s"].engine.execute(who("second"), job)
    assert (got["state"], got["last_code"], got["attempts"], got["receipt"]) == ("HELD", "WAITS_FOR_RELEASE", 0, None)
    # the hash of the piece without its approval does not get around it, on either platform
    sha, wa = approved_sha(admin_engine, aid), F.WA._wa_account(admin_engine, f"m44yt-{uuid.uuid4().hex[:8]}", brand=B, prop=PROP)
    for acc, fmt, content in ((channel(env, admin_engine, connect=True), "long_video", {**DECIDED, "format": "long_video", "title": "x"}),
                              (wa, "channel_update", {"text": "x"})):
        j = env["s"].engine.submit(who("publisher"), idempotency_key=f"k-{uuid.uuid4()}", account_id=acc, asset_sha256=sha,
                                   fmt=fmt, content=content)[1]
        assert env["s"].engine.execute(who("second"), j["job_id"])["last_code"] == "WAITS_FOR_RELEASE"
    assert env["mock"].inserted == before


# ---- gap 5: the cover of a Short ---------------------------------------------------------------------------------------------
def test_the_cover_of_a_short_waits_until_youtube_is_finished(env, admin_engine):  # noqa: F811
    mock, engine = env["mock"], env["s"].engine
    cover, srt = side(env, admin_engine, jpeg(), "image/jpeg"), side(env, admin_engine, SRT % b"b", "application/x-subrip")
    job, video = rehearsal(env, admin_engine, channel(env, admin_engine, connect=True), also=(cover, srt), thumbnail_sha256=cover,
                           captions_sha256=srt, captions_language="en")
    mock.processing_polls_before_done = 10 ** 6
    got = engine.execute(who("second"), job["job_id"])
    vid = got["platform_ref"]
    assert (got["state"], got["last_code"], got["receipt"]["thumbnail"]) == ("RECONCILE_REQUIRED", "VIDEO_PROCESSING", "WAITING_FOR_PROCESSING")
    assert mock.videos[vid]["_sha256"] == video == got["receipt"]["file_sha256"] and vid not in mock.thumbnails
    got = engine.reconcile(who("second"), job["job_id"])
    assert (got["state"], got["last_code"]) == ("RECONCILE_REQUIRED", "VIDEO_PROCESSING") and vid not in mock.thumbnails
    inserted, mock.processing_polls_before_done = mock.inserted, 0
    got = engine.reconcile(who("second"), job["job_id"])
    assert (got["state"], got["receipt"]["thumbnail"], got["receipt"]["captions"]) == ("PUBLISHED", "SET", "SET")
    assert (mock.thumbnails[vid], len(mock.captions[vid]), mock.inserted) == (1, 1, inserted)


def test_a_cover_whose_approval_was_withdrawn_meanwhile_is_not_set(env, admin_engine):  # noqa: F811
    mock, engine = env["mock"], env["s"].engine
    cover = side(env, admin_engine, jpeg(), "image/jpeg")
    job, _ = rehearsal(env, admin_engine, channel(env, admin_engine, connect=True), also=(cover,), thumbnail_sha256=cover)
    mock.processing_polls_before_done = 10 ** 6
    vid = engine.execute(who("second"), job["job_id"])["platform_ref"]
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE approvals SET decision='REVOKED' WHERE approval_id=:a"), {"a": job["approval_id"]})
    mock.processing_polls_before_done = 0
    got = engine.reconcile(who("second"), job["job_id"])
    assert got["receipt"]["thumbnail"].startswith("NOT_SET:") and vid not in mock.thumbnails


def test_the_workflow_waits_for_the_processing_and_then_sets_the_cover(env, admin_engine, monkeypatch):  # noqa: F811
    from temporalio.worker import Worker

    from brain_nexus.workflows import publication as pw
    from brain_nexus.workflows.worker import connect

    mock, engine = env["mock"], env["s"].engine
    cover = side(env, admin_engine, jpeg(), "image/jpeg")
    job, _ = rehearsal(env, admin_engine, channel(env, admin_engine, connect=True), also=(cover,), thumbnail_sha256=cover)
    mock.processing_polls_before_done = 11  # an attempt asks 4 times, a lookup twice
    monkeypatch.setattr(pw, "machine_principal", lambda t, b: who("second"))
    acts, queue = pw.PublicationActivities(env["s"]), f"proto-m44yt-{uuid.uuid4().hex[:12]}"

    async def run():
        with ThreadPoolExecutor(max_workers=2) as ex:
            client = await connect()
            async with Worker(client, task_queue=queue, workflows=[pw.PublicationWorkflow], activity_executor=ex,
                              activities=[acts.publication_attempt, acts.publication_reconcile]):
                return await client.execute_workflow(
                    pw.PublicationWorkflow.run, pw.PublicationInput(T1, B, job["job_id"], processing_wait_s=0.1, reconcile_tries=1),
                    id=f"m44yt-{job['job_id']}", task_queue=queue, execution_timeout=timedelta(seconds=60))

    out = asyncio.run(run())
    assert out["state"] == "PUBLISHED" and [h["code"] for h in out["history"][:2]] == ["VIDEO_PROCESSING"] * 2, out
    assert mock.thumbnails[engine.get(who("publisher"), job["job_id"])["platform_ref"]] == 1


# ---- gap 6: cover and captions are checked like the video -----------------------------------------------------------------
@pytest.mark.parametrize("key", ["thumbnail_sha256", "captions_sha256"])
def test_cover_and_captions_need_approval_rights_and_real_material(env, admin_engine, key):  # noqa: F811
    data, mime = ((lambda: jpeg()), "image/jpeg") if key == "thumbnail_sha256" else (
        (lambda: SRT % uuid.uuid4().hex.encode()), "application/x-subrip")
    stranger = side(env, admin_engine, data(), mime)                         # in the library, in no approved piece
    uncleared = side(env, admin_engine, data(), mime, youtube=False)         # cleared for WhatsApp only
    fixture = side(env, admin_engine, data(), mime, youtube=False, synthetic=True, source="synthetic", cleared=False)
    name = "COVER" if key == "thumbnail_sha256" else "CAPTIONS"
    for sha, code in ((stranger, f"{name}_NOT_APPROVED"), (uncleared, "RIGHTS_NOT_CLEARED"), (fixture, None)):
        aid, *_ = made(env, admin_engine, also=() if sha == stranger else (sha,))
        got = code_of(plan, env, aid, channel(env, admin_engine), **{key: sha})
        assert got == code or (code is None and got == "TEST_FIXTURE_NOT_PUBLISHABLE"), got


def test_the_captions_of_another_piece_are_refused_and_its_cover_is_not(env, admin_engine):  # noqa: F811
    cover, srt = side(env, admin_engine, jpeg(), "image/jpeg"), side(env, admin_engine, SRT % b"c", "application/x-subrip")
    made(env, admin_engine, also=(cover, srt))
    aid, *_ = made(env, admin_engine)
    assert code_of(plan, env, aid, channel(env, admin_engine), captions_sha256=srt) == "CAPTIONS_NOT_APPROVED"
    assert plan(env, aid, channel(env, admin_engine), thumbnail_sha256=cover)[0]


def test_a_test_file_of_a_test_client_is_refused_as_cover_even_in_a_rehearsal(env, admin_engine):  # noqa: F811
    cover = side(env, admin_engine, jpeg(), "image/jpeg")
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO internal_test_clients (tenant_id, marked_by) VALUES (:t, 'test')"), {"t": T1})
    assert code_of(env["s"].engine.submit, who("publisher"), idempotency_key=f"k-{uuid.uuid4()}", fmt="long_video",
                   account_id=channel(env, admin_engine), asset_sha256=env["assets"].add(mp4(1920, 1080)),
                   content={**DECIDED, "format": "long_video", "title": "x", "thumbnail_sha256": cover}) == "DEVELOPMENT_TEST_OUTPUT"


# ---- gap 7: facts are measured ------------------------------------------------------------------------------------------------
def test_typed_facts_are_replaced_by_the_facts_of_the_file(env, admin_engine):  # noqa: F811
    account, engine = channel(env, admin_engine), env["s"].engine
    typed = {**DECIDED, "title": "x", "duration_seconds": 5, "file_size_bytes": 1, "mime_type": "video/quicktime", "width": 9,
             "height": 16}

    def submit(video, fmt, **kw):
        return engine.submit(who("publisher"), idempotency_key=f"k-{uuid.uuid4()}", account_id=account, fmt=fmt,
                             asset_sha256=env["assets"].add(video), content={**typed, "format": fmt, **kw})[1]["content"]

    def issues(*a, **kw):
        with pytest.raises(EngineError) as e:
            submit(*a, **kw)
        return {i["code"] for i in e.value.details["issues"] if i["severity"] == "error"}

    video = mp4(1920, 1080, 700)
    c = submit(video, "long_video", thumbnail_sha256=env["assets"].add(jpeg(1280, 720)), thumbnail_mime="image/png")
    assert (c["duration_seconds"], c["file_size_bytes"], c["mime_type"], c["width"], c["height"]) == (
        700.0, len(video), "video/mp4", 1920, 1080)
    assert (c["thumbnail_mime"], c["thumbnail_width"], c["thumbnail_height"]) == ("image/jpeg", 1280, 720)
    assert issues(mp4(1920, 1080), "short_video") == {"SHORT_NOT_VERTICAL"}
    assert issues(mp4(seconds=200), "short_video") == {"TOO_LONG"}
    assert issues(os.urandom(500), "short_video") == {"DURATION_UNKNOWN", "FILE_NOT_MEASURED"}
    assert issues(mp4(), "short_video", thumbnail_sha256=env["assets"].add(b"no picture"), thumbnail_mime="image/png") == {
        "THUMBNAIL_INCOMPLETE"}


def test_the_ordinary_job_route_makes_the_job_of_an_approved_piece(env, admin_engine, db, settings):  # noqa: F811
    from fastapi.testclient import TestClient

    from brain_nexus.app import create_app
    from brain_nexus.core.authz import DevTokenAuthenticator

    class SignedIn(DevTokenAuthenticator):
        def authenticate(self, *a, **kw):
            return who("publisher")

    app = create_app(settings=settings, db=db, authn=SignedIn({}))
    app.state.publishing_services = env["s"]
    aid, s, video = made(env, admin_engine)
    r = TestClient(app).post("/sandbox/v1/publishing/jobs", headers={"Authorization": "Bearer x", "Idempotency-Key": uuid.uuid4().hex},
                             json={"account_id": channel(env, admin_engine), "asset_sha256": approved_sha(admin_engine, aid),
                                   "format": "short_video", "content": DECIDED, "approval_id": aid})
    assert r.status_code == 201, r.text
    assert (r.json()["content"]["media_sha256"], r.json()["content"]["title"]) == (video, s["title"])
