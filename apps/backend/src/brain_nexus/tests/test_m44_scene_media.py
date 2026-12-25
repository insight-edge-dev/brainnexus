"""Mission 44 (beyond RC4): a stored picture or silent clip behind a section of a composed video. Real FFmpeg, no
database, no network."""

from __future__ import annotations

import io
import json
import subprocess

import pytest
from PIL import Image

from brain_nexus.media.composer.produce import ProductionError, produce
from brain_nexus.media.render import engine
from brain_nexus.media.render.pipelines import RenderContext
from brain_nexus.media.rights import Provenance
from brain_nexus.media.store import LocalAssetStore

pytestmark = pytest.mark.skipif(engine.ffmpeg_path() is None, reason="FFmpeg is not installed")
T, B = "tenant-m44sm", "brand-m44sm"
SYN = Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True, recorded_by="test")


@pytest.fixture
def ctx(tmp_path):
    return RenderContext(store=LocalAssetStore(tmp_path / "store"), tenant_id=T, brand_id=B, as_of="2026-12-25T00:00:00Z",
                         workdir=tmp_path / "w", recorded_by="test")


def picture() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (400, 300), (200, 30, 30)).save(buf, "PNG")
    return buf.getvalue()


def clip(folder, ms: int = 700) -> bytes:
    out = folder / "roll.mp4"
    subprocess.run([str(engine.ffmpeg_path()), "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    f"color=c=0x1010e0:s=120x68:r=8:d={ms / 1000}", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out)],
                   check=True, timeout=60)
    return out.read_bytes()


def request(refs, fmt="youtube_short", sections=None):
    return {"format": fmt, "scale": 12, "fps": 8, "scene_media": refs, "script": {
        "script_id": "m44-sm", "title": "A plan first", "brand_name": "Sandbox Brand", "cta": "Save this", "sections": sections or [
            {"kind": "hook", "heading": "Write the plan", "text": "Write the plan before the trade and keep it short."},
            {"kind": "point", "heading": "Record it", "text": "Record each decision in a journal and review it later."},
            {"kind": "disclosure", "text": "Educational content only. Not financial advice."}]}}


def colour(data: bytes, at: float, folder) -> tuple[int, int, int]:
    src, png = folder / "v.mp4", folder / "f.png"
    src.write_bytes(data)
    subprocess.run([str(engine.ffmpeg_path()), "-loglevel", "error", "-y", "-ss", f"{at:.2f}", "-i", str(src), "-frames:v",
                    "1", str(png)], check=True, timeout=60)
    im = Image.open(png).convert("RGB")
    return im.getpixel((im.width // 2, im.height // 5))  # above the heading


def test_a_picture_and_a_clip_stand_behind_their_sections(ctx, tmp_path):
    pic = ctx.store.put(T, B, picture(), SYN, label="picture").sha256
    roll = ctx.store.put(T, B, clip(tmp_path), SYN, label="clip").sha256
    res = produce(ctx, request([{"section_index": 0, "asset_sha256": pic, "provider_id": "openai"},
                                {"section_index": 1, "asset_sha256": roll, "provider_id": "heygen"}]))
    assert res["status"].startswith("PRODUCED"), res["validation"]
    video = next(a for a in res["assets"] if a["role"] == "video")
    data = ctx.store.get(T, B, video["asset_sha256"])
    board = json.loads(ctx.store.get(T, B, next(a for a in res["assets"] if a["role"] == "storyboard")["asset_sha256"]))
    mid = {s["section_index"]: (s["start_ms"] + s["duration_ms"] / 2) / 1000 for s in board["scenes"] if s["section_index"] in (0, 1)}
    r, g, b = colour(data, mid[0], tmp_path)
    assert r > 120 and r > 2 * b, (r, g, b)        # the red picture
    r, g, b = colour(data, mid[1], tmp_path)
    assert b > 120 and b > 2 * r, (r, g, b)        # the blue clip, held after its end
    assert {pic, roll} <= {x["asset_sha256"] for x in res["inputs"]}


def test_scene_media_is_refused_where_it_cannot_stand(ctx, tmp_path):
    pic = ctx.store.put(T, B, picture(), SYN, label="picture").sha256
    ref = [{"section_index": 0, "asset_sha256": pic}]
    talk = [{"kind": "presenter", "text": "Here is the plan.", "speaker": "Host"},
            {"kind": "disclosure", "text": "Educational content only."}]
    for bad in (request(ref, fmt="static_post"), request(ref, sections=talk), request([{**ref[0], "section_index": 9}])):
        with pytest.raises(ProductionError) as e:
            produce(ctx, bad)
        assert e.value.code == "INPUT_INVALID"
    other = LocalAssetStore(tmp_path / "store").put("tenant-other", "brand-other", picture() + b"x", SYN, label="x").sha256
    with pytest.raises(ProductionError):  # another client's file is never found
        produce(ctx, request([{**ref[0], "asset_sha256": other}]))
