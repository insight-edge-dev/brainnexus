"""Mission 45 (C051): a Short cut out of the stored long film: whole scenes, captions for a phone, own check, own acceptance, own approval.

The film is a small one that FFmpeg makes here: one colour and one tone for each scene, so a frame says which scene it is. No provider
is asked and nothing is ordered; the database is a throwaway one.
"""

from __future__ import annotations

import io
import json
import os
import uuid

import pytest
from sqlalchemy import text

from brain_nexus.media.creative import film_cut as F
from brain_nexus.media.render import engine
from brain_nexus.media.rights import Provenance
from brain_nexus.media.store import LocalAssetStore
from brain_nexus.tests import m45_content_support as S
from brain_nexus.tests.conftest import T1

# scene, unit, start, length (ms), colour: opening, the two points of the piece ("Begin" has two scenes), the end
SCENES = [("s1", "open", 0, 2000, "0xC02020"), ("s2", "one", 2000, 1500, "0x20C020"), ("s3", "one", 3500, 1500, "0x20A060"),
          ("s4", "two", 5000, 3000, "0x2020C0"), ("s5", "end", 8000, 2000, "0xC0C020")]
UNITS = [{"unit_id": "open", "headline": "What comes first?"}, {"unit_id": "one", "headline": "Begin"}, {"unit_id": "two", "headline": "Go on"},
         {"unit_id": "end", "headline": "Read it again next week."}]
HEADINGS = ["Begin", "Go on"]
SRT = """1
00:00:00,200 --> 00:00:01,800
What comes first?

2
00:00:02,300 --> 00:00:04,800
Write the limit down.

3
00:00:05,300 --> 00:00:07,800
Look at it every week.

4
00:00:08,200 --> 00:00:09,800
Read it again next week.
"""
VIDEO = {"fps": 25, "duration_ms": 10_000, "scenes": [{"scene_id": s, "unit_id": u, "start_ms": a, "duration_ms": d} for s, u, a, d, _ in SCENES],
         "transitions": [{"into": s, "at_ms": a, "duration_ms": 200} for s, _, a, _, _ in SCENES[1:]]}


# ---- what is taken --------------------------------------------------------------------------------------------------------------
def test_only_whole_scenes_are_taken_and_the_opening_and_the_end_always():
    # scenes that follow each other stay together; a part begins after the way into its scene and ends before the way out of it
    assert [(w.key, w.start_ms, w.end_ms) for w in F.plan(VIDEO, UNITS, HEADINGS, [2])] == [("opening", 0, 2000), ("point_2", 5200, 10_000)]
    assert [(w.key, w.start_ms, w.end_ms) for w in F.plan(VIDEO, UNITS, HEADINGS, [1])] == [("opening", 0, 5000), ("end", 8200, 10_000)]
    assert F.length_ms(F.plan(VIDEO, UNITS, HEADINGS, [1, 2])) == 10_000


def test_a_film_that_cannot_be_cut_says_why():
    with pytest.raises(F.CutRefused, match="Point 3 has no scene"):
        F.plan(VIDEO, UNITS, [*HEADINGS, "Never shown"], [3])
    with pytest.raises(F.CutRefused, match="no opening or no end"):
        F.plan({**VIDEO, "scenes": VIDEO["scenes"][1:]}, UNITS, HEADINGS, [2])
    with pytest.raises(F.CutRefused, match="no opening or no end"):
        F.plan({**VIDEO, "scenes": VIDEO["scenes"][:4]}, UNITS, HEADINGS, [2])


def cut(**change) -> F.Cut:
    return F.Cut(**{"video_sha256": "a" * 64, "audio_sha256": "b" * 64, "film_sha256": "c" * 64, "windows": F.plan(VIDEO, UNITS, HEADINGS, [2]), "fps": 25,
                    "language": "en", "title": "Position size in three steps", "notice": "For education only.", "srt": SRT, "synthetic": True,
                    "most_ms": 60_000, **change})


def test_the_captions_keep_the_times_of_the_film_in_the_new_order():
    cues, spoken = F.captions_of(cut(words=[("first?", 1500, 1790), ("limit", 2700, 3000), ("Look", 5300, 5500), ("week.", 9500, 9790)]))
    assert [(c.index, c.start_ms, c.end_ms, " ".join(c.lines)) for c in cues] == [
        (1, 200, 1800, "What comes first?"), (2, 2100, 4600, "Look at it every week."), (3, 5000, 6600, "Read it again next week.")]
    assert spoken == [("first?", 1500, 1790), ("Look", 2100, 2300), ("week.", 6300, 6590)]  # the words of the left out point are gone
    with pytest.raises(F.CutRefused, match="captions of the film"):
        F.captions_of(cut(srt="no times here"))


def test_everything_stands_in_the_free_area_or_it_is_refused():
    from brain_nexus.media.composer import captions as C
    from brain_nexus.media.creative.formats import safe_zone

    safe, font = safe_zone("9:16", F.FRAME, brand_id="any"), C.font_for("any", "en")
    at = F.layout(cut(), font, safe, (1920, 1080))
    band, foot = at["band"], F.FRAME[1] - safe["bottom_px"]
    assert safe["top_px"] <= at["title_y"] < at["film_y"] and at["film_y"] + at["film_h"] <= band.y and band.y + band.h <= at["notice_y"] < foot
    assert band.x >= safe["left_px"] and band.x + band.w <= F.FRAME[0] - safe["right_px"] and band.font_px >= 56
    with pytest.raises(F.CutRefused, match="too long"):
        F.layout(cut(notice="A very long notice of a client. " * 30), font, safe, (1920, 1080))


def test_a_job_without_a_cut_keeps_its_fingerprint():
    from brain_nexus.media.media_jobs import validate_params

    old = {"asset_sha256": "a" * 64}
    assert "cut" not in validate_params("delivery_transcode", old)
    assert F.Cut.model_validate(validate_params("delivery_transcode", {**old, "cut": cut().model_dump(mode="json")})["cut"]) == cut()


# ---- the file -------------------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def film(tmp_path_factory) -> dict[str, bytes]:
    """The joined scenes without captions and sound, and the finished sound."""
    if not engine.capabilities().subtitle_burn_in:
        pytest.skip("this FFmpeg cannot draw captions")
    d = tmp_path_factory.mktemp("film")
    ins, snd = [], []
    for n, (_, _, _, ms, colour) in enumerate(SCENES):
        ins += ["-f", "lavfi", "-t", str(ms / 1000), "-i", f"color=c={colour}:s=640x360:r=25"]
        snd += ["-f", "lavfi", "-t", str(ms / 1000), "-i", f"sine=frequency={300 + 100 * n}:sample_rate=48000"]
    k = len(SCENES)
    engine.run_ffmpeg(["-y", *ins, "-filter_complex", "".join(f"[{i}:v]" for i in range(k)) + f"concat=n={k}:v=1:a=0[v]", "-map", "[v]", "-c:v", "libx264",
                       "-pix_fmt", "yuv420p", "-preset", "ultrafast", "film.mp4"], cwd=d, timeout_s=120)
    engine.run_ffmpeg(["-y", *snd, "-filter_complex", "".join(f"[{i}:a]" for i in range(k)) + f"concat=n={k}:v=0:a=1[a]", "-map", "[a]", "-ac", "2", "mix.wav"],
                      cwd=d, timeout_s=120)
    return {"video": (d / "film.mp4").read_bytes(), "audio": (d / "mix.wav").read_bytes()}


def colour_at(mp4: bytes, folder, ms: int) -> tuple[int, ...]:
    """The middle of the film area in the upright file."""
    from PIL import Image

    from brain_nexus.media.render import video as V

    f = folder / f"{uuid.uuid4().hex}.mp4"
    f.write_bytes(mp4)
    im = Image.open(io.BytesIO(V.poster_frame(f, at_ms=ms).read_bytes())).convert("RGB")
    assert im.size == F.FRAME
    at = F.layout(cut(), *_font_and_area(), (640, 360))
    return im.getpixel((540, at["film_y"] + at["film_h"] // 2))


def _font_and_area():
    from brain_nexus.media.composer import captions as C
    from brain_nexus.media.creative.formats import safe_zone

    return C.font_for("any", "en"), safe_zone("9:16", F.FRAME, brand_id="any")


def like(got: tuple[int, ...], colour: str) -> bool:
    want = [int(colour[i:i + 2], 16) for i in (2, 4, 6)]
    return all(abs(a - b) < 40 for a, b in zip(got, want, strict=True))


def test_the_short_is_made_of_the_film_and_shows_the_chosen_scenes(film, tmp_path):
    from brain_nexus.media.render.pipelines import RenderContext

    store = LocalAssetStore(tmp_path / "store")
    ctx = RenderContext(store=store, tenant_id="t-cut", brand_id="b-cut", as_of="2026-12-27T00:00:00Z", recorded_by="test", correlation_id="cut", db=None)
    prov = Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True, recorded_by="test")
    v, a = (store.put("t-cut", "b-cut", film[k], prov).sha256 for k in ("video", "audio"))
    made = F.render(ctx, cut(video_sha256=v, audio_sha256=a))
    assert {c["key"]: c["ok"] for c in made["checks"]} == {k: True for k in ("whole", "file", "captions", "safe_area", "notice")} | (
        {"loudness": True} if len(made["checks"]) == 6 else {}), made["checks"]
    assert made["duration_ms"] == 6800 and made["synthetic"] is True
    mp4 = store.get("t-cut", "b-cut", made["files"]["video"])
    # opening, the second point, the end; nothing of the first point
    assert like(colour_at(mp4, tmp_path, 1000), SCENES[0][4]) and like(colour_at(mp4, tmp_path, 3000), SCENES[3][4]) and like(colour_at(mp4, tmp_path, 6000), SCENES[4][4])
    assert like(colour_at(mp4, tmp_path, 2050), SCENES[3][4])  # no frame of the left out scene at the seam
    head = store.head("t-cut", "b-cut", made["files"]["video"])
    assert {v, a, "c" * 64} <= set(head.provenance.derived_from) and head.provenance.synthetic and "TEST FIXTURE" in head.label
    srt = store.get("t-cut", "b-cut", made["files"]["srt"]).decode()
    assert "Look at it every week." in srt and "Write the limit down." not in srt
    with pytest.raises(F.CutRefused, match="at most 5"):
        F.render(ctx, cut(video_sha256=v, audio_sha256=a, most_ms=5000))


# ---- the way of a person ---------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory, admin_engine):
    S.wipe(admin_engine)
    with S.app(db, settings, tmp_path_factory) as client:
        yield client
    clean_up(admin_engine)


def clean_up(e) -> None:
    S.wipe(e)
    with e.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("client_content_requests", "creative_qc_reports", "creative_briefs"):
            x.execute(text(f"DELETE FROM {t} WHERE brand_id = :b"), {"b": S.A})
        x.execute(text("DELETE FROM brain_executions WHERE idempotency_key LIKE 'm45c-%'"))


@pytest.fixture(autouse=True)
def clean(request):
    yield
    if "admin_engine" in request.fixturenames:
        clean_up(request.getfixturevalue("admin_engine"))


def stored_film(e, db, film, title: str = "Position size in three steps", **video) -> dict:
    """A finished long video whose parts and record are stored, as the render of a real piece leaves them."""
    from brain_nexus.media import media_jobs as mj

    p = S.finished(e, title, pipeline="longform")
    store = LocalAssetStore(os.environ["BN_MEDIA_STORE_DIR"])
    prov = Provenance(source="sandbox_rendered", license_status="UNKNOWN", synthetic=False, derived_from=(p["main"],), recorded_by="test")
    v, a = (store.put(T1, S.A, film[k], prov).sha256 for k in ("video", "audio"))
    mj.register_outputs(db, store, T1, S.A, [v, a], actor_id="m45c", actor_human=True)
    bf, qc = f"bf-{uuid.uuid4().hex[:16]}", f"qc-{uuid.uuid4().hex[:16]}"
    made = {"synthetic": False, "video": {**VIDEO, "primary_sha256": p["main"], "joined_sha256": v, "audio_sha256": a, "srt": SRT,
                                          "caption_timing": "estimated_from_text", **video}}
    with e.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("INSERT INTO creative_briefs (brief_id, tenant_id, brand_id, batch_id, slot, format_key, platform, topic_key, layout_family, brief,"
                       " brief_sha256, status, approval_effect, synthetic, created_by) VALUES (:i, :t, :b, :bt, 0, 'longform', 'youtube', 'x', 'x', CAST(:br AS"
                       " jsonb), :h, 'BRIEF_READY_PENDING_HUMAN_REVIEW', 'NONE', false, 'm45c')"),
                  {"i": bf, "t": T1, "b": S.A, "bt": f"bt-{uuid.uuid4().hex[:16]}", "br": json.dumps({"units": UNITS}), "h": "0" * 64})
        x.execute(text("INSERT INTO creative_qc_reports (report_id, tenant_id, brand_id, brief_id, verdict, attempts, report, report_sha256, synthetic, created_by)"
                       " VALUES (:i, :t, :b, :bf, 'QC_PASSED_PENDING_HUMAN_REVIEW', 1, CAST(:r AS jsonb), :h, false, 'm45c')"),
                  {"i": qc, "t": T1, "b": S.A, "bf": bf, "r": json.dumps({"production": made}), "h": "0" * 64})
        stages = x.execute(text("SELECT result->'stages' FROM brain_executions WHERE execution_id = :e"), {"e": p["run"]}).scalar()
        next(s for s in stages if s["key"] == "video_composition")["evidence"]["design"]["report_id"] = qc
        x.execute(text("UPDATE brain_executions SET result = jsonb_set(result, '{stages}', CAST(:s AS jsonb)) WHERE execution_id = :e"),
                  {"s": json.dumps(stages), "e": p["run"]})
    return p


def derived(c, who, p, path="", body=None, **kw):
    return S.call(c, who, f"content/items/{p['id']}/derived{path}", body, **kw)


def fetch(c, who, p, sha) -> int:
    return c.get(f"/sandbox/v1/content/items/{p['id']}/media/{sha}/preview", headers={"Authorization": f"Bearer {S.TOK[who]}"}).status_code


def test_from_the_long_film_to_an_upright_version_with_its_own_approval(c, db, admin_engine, film):
    p = stored_film(admin_engine, db, film)
    short = {"platform": "youtube", "format": "short"}
    native = f"content/items/{p['id']}/native"
    S.call(c, "maker", native, short, code=409, error="FORMAT_NOT_POSSIBLE")  # a wide film is no Short
    (s,) = derived(c, "maker", p, "/short", {"points": [2]})["shorts"]
    path = f"/{s['derived_id']}"
    for who, code in (("viewer", 403), ("padmin", 403), ("neighbour", 404), ("stranger", 404)):
        derived(c, who, p, path + "/cut", {"revision": 1}, code=code)
    derived(c, "maker", p, path + "/cut", {"revision": 2}, code=409, error="VERSION_CHANGED")
    (s,) = derived(c, "maker", p, path + "/cut", {"revision": 1})["shorts"]
    made = s["body"]["cut"]
    assert s["revision"] == 2 and s["state"] == "draft" and not s["problems"] and s["body"]["seconds"] == 6.8 and all(x["ok"] for x in made["checks"])
    assert [w["key"] for w in made["windows"]] == ["opening", "point_2"] and made["synthetic"] is False
    derived(c, "maker", p, path + "/cut", {"revision": 2}, code=409, error="NOTHING_CHANGED")
    # before somebody accepted it: people of the content see the file, a client does not, nobody else ever does, and it cannot be used
    video = made["files"]["video"]
    assert [fetch(c, w, p, video) for w in ("maker", "editor", "viewer", "neighbour", "stranger")] == [200, 200, 404, 404, 404]
    S.call(c, "maker", native, short, code=409, error="FORMAT_NOT_POSSIBLE")
    decide = {"revision": 2, "accept": True, "note": "Watched it to the end."}
    derived(c, "maker", p, path + "/decision", decide, code=409, error="SECOND_PERSON")
    (s,) = derived(c, "editor", p, path + "/decision", decide)["shorts"]
    assert s["state"] == "accepted" and s["request_id"] is None and fetch(c, "viewer", p, video) == 200
    with db.scoped(T1, S.A) as conn:  # nothing was ordered and no new piece was asked for
        assert conn.execute(text("SELECT count(*) FROM client_content_requests WHERE brand_id = :b"), {"b": S.A}).scalar() == 0
        assert conn.execute(text("SELECT count(*) FROM brain_executions WHERE brand_id = :b"), {"b": S.A}).scalar() == 1
    (n,) = S.call(c, "maker", native, short)["versions"]
    assert n["files"]["media"] == [video] and n["files"]["thumbnail"] == [made["files"]["poster"]] and set(n["files"]["captions"]) == {made["files"]["srt"], made["files"]["vtt"]}
    assert n["approval"] is None  # the acceptance of the cut approves no publication
    (n,) = S.call(c, "maker", f"{native}/{n['native_id']}/ask", {"revision": 1})["versions"]
    a = n["approval"]
    S.call(c, "approver", f"approvals/{a['approval_id']}/decision",
           {"decision": "approve", "asset_hash": a["asset_hash"], "content_version": 1, "for_publication": True, "passport_sha256": n["passport_sha256"],
            "confirmed_checks": ["picture"]})  # somebody listened to it
    (n,) = S.call(c, "maker", native)["versions"]
    assert (n["approval"]["decision"], n["approval"]["for_publication"]) == ("GO", True)
    # other words of the piece: the cut belongs to the old ones and no new version takes it
    S.change(admin_engine, p, script=S.words("Position size, new words"))
    assert derived(c, "maker", p)["shorts"][0]["outdated"]


def test_a_film_without_stored_parts_is_not_cut_and_a_plan_that_changes_loses_its_file(c, db, admin_engine, film):
    bare = S.finished(admin_engine, "Parts are gone", pipeline="longform")
    (s,) = derived(c, "maker", bare, "/short", {"points": [2]})["shorts"]
    r = derived(c, "maker", bare, f"/{s['derived_id']}/cut", {"revision": 1}, code=409, error="FORMAT_NOT_POSSIBLE")
    assert "not stored" in json.dumps(r)
    mute = stored_film(admin_engine, db, film, "No captions", srt="")
    (s,) = derived(c, "maker", mute, "/short", {"points": [2]})["shorts"]
    assert "no captions" in json.dumps(derived(c, "maker", mute, f"/{s['derived_id']}/cut", {"revision": 1}, code=409, error="FORMAT_NOT_POSSIBLE"))
    p = stored_film(admin_engine, db, film, "Changed again")
    (s,) = derived(c, "maker", p, "/short", {"points": [2]})["shorts"]
    derived(c, "maker", p, f"/{s['derived_id']}/cut", {"revision": 1})
    (s,) = derived(c, "maker", p, "/short", {"points": [1]})["shorts"]
    assert s["revision"] == 3 and not s["body"].get("cut")
    (s,) = derived(c, "maker", p, f"/{s['derived_id']}/cut", {"revision": 3})["shorts"]
    assert [w["key"] for w in s["body"]["cut"]["windows"]] == ["opening", "end"]
