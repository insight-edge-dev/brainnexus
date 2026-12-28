"""A release by hand for YouTube (Mission 45, PROPOSED; closed by default): planning with a preview, three people, a private
upload by a person, and a link that counts once.

As for WhatsApp the steps run with a staging configuration on the throwaway database. Google is the mock in memory; nobody
uploads anything, and a "video" recorded here is a row in the throwaway database.
"""

from __future__ import annotations

import io
import json
import uuid
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.contracts import Scope
from brain_nexus.publishing import manual_release as MR
from brain_nexus.publishing.engine.service import EngineError
from brain_nexus.publishing.youtube import from_approved as YA
from brain_nexus.publishing.youtube import package as YP
from brain_nexus.publishing.youtube.adapter import video_body
from brain_nexus.publishing.platforms.formats import YouTubeMetadata
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests import test_m44_youtube_from_approved as Y
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m44_manual_release import clean, http, who  # noqa: F401 (fixtures)
from brain_nexus.tests.test_m44_manual_release import env as release_env  # noqa: F401 (fixture)
from brain_nexus.tests.test_m44_youtube_from_approved import env, quick  # noqa: F401 (fixtures)

UC = "UC" + "a" * 22
CHANNEL = f"https://www.youtube.com/channel/{UC}"


def vid() -> str:
    return uuid.uuid4().hex[:11]


@pytest.fixture
def yt(env):  # noqa: F811
    env["s"].release.environ = R.OPEN_ENV
    return {**env, "rel": env["s"].release}


def planned(env, admin_engine, **decided) -> tuple[str, str]:  # noqa: F811
    aid, *_ = Y.made(env, admin_engine)
    account = Y.channel(env, admin_engine)
    return Y.plan(env, aid, account, **decided)[1]["job_id"], account


def request(env, job, name="publisher", url=CHANNEL):  # noqa: F811
    return env["rel"].request(who(name), job, channel_url=url, reason="first private upload")["release_id"]


def upto(env, job, state="PLACED") -> str:  # noqa: F811
    rel, seen, rid = env["rel"], R.shown(env["rel"], job), request(env, job)
    if state in ("REVIEWED", "GO", "PLACED"):
        rel.review(who("reviewer"), rid, **seen, **R.EV, reason="reviewed")
    if state in ("GO", "PLACED"):
        rel.go(who("go"), rid, **seen, **R.EV, reason="GO for one upload")
    if state == "PLACED":
        rel.place(who("publisher"), rid, **seen, reason="uploading now")
    return rid


def receipt(env, rid, job, url, name="publisher", **change):  # noqa: F811
    body = {"placement_url": url, "observed_at": datetime.now(timezone.utc), "note": "seen in YouTube Studio",
            "asset_sha256": env["s"].engine.get(who("publisher"), job)["asset_sha256"], "visibility": "private", **change}
    return env["rel"].receipt(who(name), rid, **body)


# ---- planning ------------------------------------------------------------------------------------------------------
def test_the_preview_is_exactly_the_job(yt, admin_engine):
    cover, srt = Y.side(yt, admin_engine, Y.jpeg(), "image/jpeg"), Y.side(yt, admin_engine, Y.SRT % b"p", "application/x-subrip")
    foreign = Y.side(yt, admin_engine, Y.jpeg(), "image/jpeg")  # of no approved piece
    aid, s, video = Y.made(yt, admin_engine, also=(cover, srt))
    account, engine = Y.channel(yt, admin_engine), yt["s"].engine
    got = YA.choices(engine, who("publisher"), aid)
    assert [c["sha256"] for c in got["covers"] if c["of_this_piece"]] == [cover] and got["captions"] == [
        {"sha256": srt, "mime_type": "application/x-subrip"}] and foreign not in json.dumps(got) and got["language"] == "en"
    decided = {**Y.DECIDED, "thumbnail_sha256": cover, "captions_sha256": srt}
    p = YA.preview(engine, who("publisher"), approval_id=aid, account_id=account, decisions=decided)
    with admin_engine.connect() as c:
        assert not c.execute(text("SELECT count(*) FROM publication_jobs WHERE account_id=:a"), {"a": account}).scalar()
    assert (p["title"], p["format"], [f["role"] for f in p["files"]]) == (s["title"], "short_video", ["video", "cover", "captions"])
    say = {x["label"]: x["value"] for x in p["settings"]}
    assert say["Visibility"].startswith("Private") and say["Paid promotion"] == "No paid promotion" and say["Language"] == "English"
    with pytest.raises(EngineError) as e:  # agreed to something else
        YA.plan(engine, who("publisher"), approval_id=aid, account_id=account, idempotency_key="k-preview-1",
                decisions={**decided, "paid_promotion": True}, seen=p["content_sha256"])
    assert e.value.code == "PREVIEW_CHANGED"
    _, job = YA.plan(engine, who("publisher"), approval_id=aid, account_id=account, idempotency_key="k-preview-2",
                     decisions=decided, seen=p["content_sha256"])
    pack = yt["rel"].package(who("publisher"), job["job_id"])[0]
    assert pack["content_sha256"] == p["content_sha256"] and pack["files"] == p["files"] and pack["settings"] == p["settings"]
    body = video_body(YouTubeMetadata.model_validate(job["content"]))
    assert body["paidProductPlacementDetails"] == {"hasPaidProductPlacement": False}
    assert body["snippet"]["defaultLanguage"] == body["snippet"]["defaultAudioLanguage"] == "en"
    # and once more the same piece: refused already in the preview
    assert Y.code_of(YA.preview, engine, who("publisher"), approval_id=aid, account_id=account, decisions=decided) == "DUPLICATE_PUBLICATION"


@pytest.mark.parametrize(("make", "decided", "code"), [
    ({"kind": "SANDBOX_SYNTHETIC"}, {}, "REHEARSAL_APPROVAL"), ({"cleared": False}, {}, "RIGHTS_NOT_CLEARED"),
    ({}, {"paid_promotion": None}, "DECISION_MISSING"), ({}, {"contains_synthetic_media": False}, "SYNTHETIC_MEDIA_NOT_DECLARED"),
    ({}, {"thumbnail_sha256": "5" * 64}, "TEST_FIXTURE_NOT_PUBLISHABLE"), ({}, {"title": "Typed"}, "DECISION_MISSING"),
])
def test_the_preview_refuses_what_the_job_would_refuse(yt, admin_engine, make, decided, code):
    aid, *_ = Y.made(yt, admin_engine, **make)
    account, d = Y.channel(yt, admin_engine), {**Y.DECIDED, **decided}
    a = Y.code_of(YA.preview, yt["s"].engine, who("publisher"), approval_id=aid, account_id=account, decisions=d)
    assert a == Y.code_of(Y.plan, yt, aid, account, **decided)
    assert a == code or code == "TEST_FIXTURE_NOT_PUBLISHABLE" and a in (code, "ORIGIN_NOT_RECORDED", "FORMAT_INVALID")


def test_a_time_in_the_past_and_another_client_are_refused(yt, admin_engine):
    aid, *_ = Y.made(yt, admin_engine)
    account, engine = Y.channel(yt, admin_engine), yt["s"].engine
    ask = {"approval_id": aid, "account_id": account, "decisions": Y.DECIDED}
    assert Y.code_of(YA.preview, engine, who("publisher"), **ask,
                     not_before=datetime.now(timezone.utc) - timedelta(minutes=1)) == "SCHEDULE_IN_PAST"
    other = who("publisher", scope=Scope(tenant_id=R.OTHER, brand_id=None, property_id=None))
    assert Y.code_of(YA.preview, engine, other, **ask) == "APPROVAL_NOT_FOUND"
    assert Y.code_of(YA.choices, engine, other, aid) == "APPROVAL_NOT_FOUND"
    assert Y.code_of(YA.preview, engine, who("approver"), **ask) == "PUBLISHER_REQUIRED"
    assert Y.code_of(YA.preview, engine, who("publisher", human=False), **ask) == "SIGNED_IN_PERSON_REQUIRED"


def test_an_unknown_platform_is_denied(yt, admin_engine):
    aid, *_ = Y.made(yt, admin_engine)
    account = Y.channel(yt, admin_engine)
    with admin_engine.begin() as c:
        c.execute(text("UPDATE social_accounts SET platform='instagram' WHERE account_id=:a"), {"a": account})
    assert Y.code_of(Y.plan, yt, aid, account) == "WRONG_CHANNEL"


# ---- the release ---------------------------------------------------------------------------------------------------
def test_closed_in_the_shipped_state(yt, admin_engine):
    job, _ = planned(yt, admin_engine)
    shut = MR.ManualRelease(yt["s"].engine, yt["s"].whatsapp_adapter, environ={})
    R.refused(shut.request, "MANUAL_RELEASE_CLOSED", who("publisher"), job, channel_url=CHANNEL, reason="why")
    assert shut.package(who("publisher"), job)[0]["notes"][0] == YP.STOP and not shut.status(who("publisher"), job)["open"]


def test_one_video_from_request_to_its_private_upload(yt, admin_engine):
    job, account = planned(yt, admin_engine)
    rel, engine, before = yt["rel"], yt["s"].engine, yt["mock"].inserted
    rid = upto(yt, job, "GO")
    assert not rel.package(who("publisher"), job)[0]["may_post"]
    placed = rel.place(who("publisher"), rid, **R.shown(rel, job), reason="uploading now")
    pack, _ = rel.package(who("publisher"), job)
    assert (placed["platform"], placed["channel_url"], pack["may_post"]) == ("youtube", CHANNEL, True)
    assert any("Private" in s for s in pack["steps"])
    # the engine and its lookup keep their hands off while a person uploads
    got = engine.reconcile(who("publisher"), job)
    assert (got["state"], got["last_code"]) == ("RECONCILE_REQUIRED", "MANUAL_WORK_ORDER_ISSUED")
    R.refused(engine.execute, "RECONCILIATION_REQUIRED", who("publisher"), job)
    R.refused(engine.resolve, "MANUAL_RELEASE_OPEN", who("publisher"), job, published=False, platform_ref=None, reason="again")
    v = vid()
    link = f"https://youtu.be/{v}?si=abc_1"
    for change, code in (({"placement_url": CHANNEL}, "PLACEMENT_URL_INVALID"),
                         ({"placement_url": f"https://youtube.example.com/watch?v={v}"}, "PLACEMENT_URL_INVALID"),
                         ({"placement_url": f"http://youtu.be/{v}"}, "PLACEMENT_URL_INVALID"),
                         ({"placement_url": f"https://youtu.be/{v}x"}, "PLACEMENT_URL_INVALID"),
                         ({"visibility": None}, "NOT_PRIVATE"), ({"visibility": "public"}, "NOT_PRIVATE"),
                         ({"asset_sha256": "0" * 64}, "ASSET_HASH_MISMATCH"),
                         ({"observed_at": datetime.now(timezone.utc) + timedelta(hours=1)}, "OBSERVED_AT_INVALID")):
        R.refused(receipt, code, yt, rid, job, change.pop("placement_url", link), **change)
    R.refused(receipt, "NOT_THE_PUBLISHER", yt, rid, job, link, name="second")
    done = receipt(yt, rid, job, link)
    assert (done["state"], done["outcome"], done["placement_url"]) == ("CLOSED", "PUBLISHED", f"https://www.youtube.com/watch?v={v}")
    j = engine.get(who("publisher"), job)
    assert (j["state"], j["synthetic"], j["platform_ref"], j["live_enabled"]) == ("PUBLISHED", False, v, False)
    assert {k: j["receipt"][k] for k in ("synthetic", "source", "privacy_status", "verified", "channel_id", "video_id")} == {
        "synthetic": False, "source": "MANUAL_ADMIN_ATTESTED", "privacy_status": "private", "verified": "FORM_OF_THE_LINK",
        "channel_id": UC, "video_id": v}
    assert yt["mock"].inserted == before  # nobody asked Google
    # the same version never goes to this channel again, also not as a new job
    _, again = engine.submit(who("publisher"), idempotency_key=f"k-{uuid.uuid4()}", account_id=account, asset_sha256=j["asset_sha256"],
                             fmt=j["format"], content=j["content"], content_version=2, approval_id=j["approval_id"])
    R.refused(request, "ALREADY_PUBLISHED", yt, again["job_id"])
    # and the link of this video proves no other one, in whatever form it is written
    other, _ = planned(yt, admin_engine)
    rid = upto(yt, other)
    for form in (link, f"https://www.youtube.com/watch?v={v}&t=3s", f"https://youtube.com/shorts/{v}",
                 f"https://studio.youtube.com/video/{v}/edit"):
        R.refused(receipt, "LINK_ALREADY_USED", yt, rid, other, form)


def test_a_link_used_by_another_client_is_refused_without_a_name(yt, admin_engine):
    job, _ = planned(yt, admin_engine)
    rid, v = upto(yt, job), vid()
    with admin_engine.begin() as c:  # the record of another client, which this one cannot see
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text(
            "INSERT INTO manual_releases (release_id, tenant_id, brand_id, account_id, job_id, approval_id, asset_sha256,"
            " content_sha256, platform, channel_url, environment, state, outcome, author_keys, signer_keys, requested_by, requester_key,"
            " reviewer_key, go_key, placer_key, placement_url, expires_at) VALUES (:i, :t, 'b', 'a', :i, :i, :h, :h, 'youtube', :u,"
            " 'staging', 'CLOSED', 'PUBLISHED', '{user:a}', '{user:b}', 'x', 'user:x', 'user:r', 'user:g', 'user:p', :l,"
            " now() + interval '1 hour')"), {"i": uuid.uuid4(), "t": R.OTHER, "h": "a" * 64, "u": CHANNEL,
                                              "l": f"https://www.youtube.com/watch?v={v}"})
    e = R.refused(receipt, "LINK_ALREADY_USED", yt, rid, job, f"https://youtu.be/{v}")
    assert R.OTHER not in str(e) and yt["s"].engine.get(who("publisher"), job)["state"] == "RECONCILE_REQUIRED"


def test_the_link_of_a_practice_delivery_never_counts(yt, admin_engine):
    account = Y.channel(yt, admin_engine, connect=True)
    mock_job, _ = Y.rehearsal(yt, admin_engine, account)
    got = yt["s"].engine.execute(who("second"), mock_job["job_id"])
    seen = got["platform_ref"] or (got["receipt"] or {}).get("video_id")
    assert seen and yt["mock"].inserted
    job, _ = planned(yt, admin_engine)
    R.refused(receipt, "STAND_IN_RECEIPT", yt, upto(yt, job), job, f"https://youtu.be/{seen}")


def test_the_people_are_three_and_none_is_an_agent(yt, admin_engine):
    job, _ = planned(yt, admin_engine)
    rel, rid, seen = yt["rel"], request(yt, job), R.shown(yt["rel"], job)
    R.refused(rel.review, "SAME_PERSON", who("publisher", "release_reviewer"), rid, **seen, **R.EV, reason="mine")
    R.refused(rel.review, "SAME_PERSON", who("approver"), rid, **seen, **R.EV, reason="mine")
    R.refused(rel.review, "WORKLOAD_IDENTITY_REFUSED", who("reviewer", actor_id="agent:A29"), rid, **seen, **R.EV, reason="an agent")
    R.refused(rel.review, "SYNTHETIC_EVIDENCE", who("reviewer"), rid, **seen, evidence_ref="MOCK-1", evidence_sha256="e" * 64, reason="why")
    rel.review(who("reviewer"), rid, **seen, **R.EV, reason="reviewed")
    R.refused(rel.go, "SAME_PERSON", who("reviewer", "release_human"), rid, **seen, **R.EV, reason="mine")
    rel.go(who("go"), rid, **seen, **R.EV, reason="one upload")
    R.refused(rel.place, "SAME_PERSON", who("go", "publisher"), rid, **seen, reason="mine")
    other = who("publisher", scope=Scope(tenant_id=R.OTHER, brand_id=None, property_id=None))
    R.refused(rel.place, "NOT_FOUND", other, rid, **seen, reason="another client")


@pytest.mark.parametrize(("url", "code"), [
    ("https://www.youtube.com/@name", "CHANNEL_URL_INVALID"), ("https://www.youtube.com/channel/UCshort", "CHANNEL_URL_INVALID"),
    ("https://example.com/channel/" + UC, "CHANNEL_URL_INVALID"), (R.CHANNEL, "CHANNEL_URL_INVALID"),
    ("https://www.youtube.com/channel/UC" + "b" * 22, "OTHER_CHANNEL")])
def test_only_the_channel_of_the_account(yt, admin_engine, url, code):
    job, account = planned(yt, admin_engine)
    with admin_engine.begin() as c:  # one client has a handle once: take it from the account of the case before
        c.execute(text("UPDATE social_accounts SET handle='old-' || account_id WHERE handle=:h"), {"h": UC})
        c.execute(text("UPDATE social_accounts SET handle=:h WHERE account_id=:a"), {"h": UC, "a": account})
    R.refused(request, code, yt, job, url=url)
    assert request(yt, job, url=f"https://studio.youtube.com/channel/{UC}/")


@pytest.mark.parametrize(("change", "code"), [
    ({"title": "Other words"}, "CONTENT_CHANGED"), ({"description": "Other"}, "CONTENT_CHANGED"),
    ({"media_sha256": "2" * 64}, "CONTENT_CHANGED"), ({"language": "hi"}, "CONTENT_CHANGED"),
    ({"thumbnail_sha256": "3" * 64}, "ORIGIN_NOT_RECORDED"), ({"privacy_status": "public"}, "NOT_PRIVATE"),
    ({"publish_at": "2031-01-01T00:00:00Z"}, "NOT_PRIVATE"), ({"paid_promotion": None}, "DECISION_MISSING"),
])
def test_what_changes_after_the_approval_stops_every_step(yt, admin_engine, change, code):
    job, _ = planned(yt, admin_engine)
    rid, seen = upto(yt, job, "REVIEWED"), R.shown(yt["rel"], job)

    def put(c, value):
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE publication_jobs SET content = content || CAST(:c AS jsonb) WHERE job_id=:j"),
                  {"c": json.dumps(value), "j": job})

    with admin_engine.begin() as c:
        put(c, change)
    R.refused(yt["rel"].go, "JOB_CHANGED", who("go"), rid, **seen, **R.EV, reason="GO")
    yt["rel"].revoke(who("go"), rid, reason="changed")
    R.refused(request, code, yt, job)  # a new release does not get past it either


def test_a_withdrawn_approval_and_an_owner_off_stop_the_upload(yt, admin_engine):
    job, _ = planned(yt, admin_engine)
    rid, seen = upto(yt, job, "GO"), R.shown(yt["rel"], job)
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO kill_switches (level, key, enabled) VALUES ('platform', 'youtube', false)"
                       " ON CONFLICT (level, key) DO UPDATE SET enabled=false"))
    try:
        R.refused(yt["rel"].place, "KILL_SWITCH", who("publisher"), rid, **seen, reason="now")
    finally:
        with admin_engine.begin() as c:
            c.execute(text("DELETE FROM kill_switches WHERE level='platform' AND key='youtube'"))
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE approvals SET decision='REJECTED' WHERE approval_id=(SELECT approval_id FROM publication_jobs"
                       " WHERE job_id=:j)"), {"j": job})
    R.refused(yt["rel"].place, "APPROVAL_NOT_GO", who("publisher"), rid, **seen, reason="now")


def test_not_uploaded_frees_the_one_place_for_both_platforms(yt, admin_engine):
    job, _ = planned(yt, admin_engine)
    rid = upto(yt, job)
    wa, _ = R.item(yt, admin_engine)
    R.refused(R.request, "ANOTHER_RELEASE_IS_OPEN", yt, wa)  # one canary, whatever the platform
    done = yt["rel"].not_placed(who("publisher"), rid, reason="the preview was wrong")
    assert (done["outcome"], yt["s"].engine.get(who("publisher"), job)["state"]) == ("NOT_PLACED", "FAILED_TERMINAL")
    assert R.request(yt, wa)


def test_a_planned_time_is_kept(yt, admin_engine):
    aid, *_ = Y.made(yt, admin_engine)
    _, job = YA.plan(yt["s"].engine, who("publisher"), approval_id=aid, account_id=Y.channel(yt, admin_engine),
                     idempotency_key=f"k-{uuid.uuid4()}", decisions=Y.DECIDED, not_before=datetime.now(timezone.utc) + timedelta(days=2))
    rid = upto(yt, job["job_id"], "GO")
    R.refused(yt["rel"].place, "NOT_DUE", who("publisher"), rid, **R.shown(yt["rel"], job["job_id"]), reason="too early")


def test_the_database_keeps_a_real_video_behind_its_release(yt, admin_engine):
    job, _ = planned(yt, admin_engine)
    rid = upto(yt, job, "GO")
    for q in ("UPDATE publication_jobs SET synthetic=false, state='PUBLISHED' WHERE job_id=:j",
              "UPDATE manual_releases SET platform='whatsapp' WHERE release_id=:r",
              "UPDATE manual_releases SET channel_url='https://www.youtube.com/channel/UCx' WHERE release_id=:r"):
        with pytest.raises(DBAPIError), admin_engine.begin() as c:
            c.execute(text(q), {"j": job, "r": rid})


def test_the_package_holds_the_exact_words_and_files(yt, admin_engine):
    job, _ = planned(yt, admin_engine)
    pack, j = yt["rel"].package(who("publisher"), job)
    data = {f["sha256"]: yt["assets"].get(T1, R.B, f["sha256"]) for f in pack["files"]}
    z = zipfile.ZipFile(io.BytesIO(YP.archive(pack, data)))
    assert z.read("title.txt").decode() == j["content"]["title"] and z.read("description.txt").decode() == j["content"]["description"]
    assert z.read(pack["files"][0]["name"]) == data[j["content"]["media_sha256"]]
    assert z.read("1-instructions.txt").decode().splitlines()[3].startswith("DO NOT UPLOAD")
    assert YP.archive(pack, data) == YP.archive(pack, data)


def test_over_http_a_shared_token_is_no_person_and_the_gate_is_closed(yt, http, admin_engine):  # noqa: F811
    from brain_nexus.tests import test_m39_wa_api as WA

    job, account = planned(yt, admin_engine)
    base, h = "/sandbox/v1/youtube", WA.H_PUB
    r = http.get(f"{base}/jobs/{job}/package", headers=h)
    assert r.status_code == 200 and r.json()["may_post"] is False, r.text
    assert http.get(f"{WA.W}/jobs/{job}/package", headers=h).json()["error_code"] == "NOT_A_WHATSAPP_JOB"
    st = http.get(f"{base}/jobs/{job}/release", headers=h).json()
    assert st["open"] is False and st["release"] is None
    r = http.post(f"{base}/jobs/{job}/release", json={"channel_url": CHANNEL, "reason": "why"}, headers=h)
    assert (r.status_code, r.json()["error_code"]) == (409, "MANUAL_RELEASE_CLOSED")
    aid, *_ = Y.made(yt, admin_engine)
    r = http.post(f"{base}/jobs/preview", json={"approval_id": aid, "account_id": account, **Y.DECIDED}, headers=h)
    assert (r.status_code, r.json()["error_code"]) == (403, "SIGNED_IN_PERSON_REQUIRED")
    r = http.post(f"{base}/jobs/preview", json={"approval_id": aid, "account_id": account}, headers=h)
    assert r.status_code in (400, 422)
    assert http.get(f"{base}/pieces/{aid}/choices", headers=h).status_code == 200
    assert http.get(f"{base}/pieces/{aid}/choices").status_code == 401
