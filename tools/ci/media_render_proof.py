"""Runs INSIDE the media image (tools/ci/media_image_check.sh): one still and one clip of about 5 s with sound, made by the
engine's own code from local test fixtures. Every picture carries the mark TEST FIXTURE, everything stays synthetic and
blocked for publishing; it is no sample of what AI providers deliver. Files and proof.json go to the folder given.

``FIXTURES`` is the test suite's fixture maker (tests/m44_media.py), mounted beside this file; tests are not in the image.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import m44_media as M

from brain_nexus.media.creative import brief as B
from brain_nexus.media.creative import produce as P
from brain_nexus.media.creative.asset_plan import plan_assets
from brain_nexus.media.creative.provider_media import ProviderInput
from brain_nexus.media.render import engine, selfcheck
from brain_nexus.media.render.pipelines import RenderContext
from brain_nexus.media.rights import Provenance
from brain_nexus.media.store import LocalAssetStore

T, BR = "tenant-a", "brand-a1"
FFPROBE = str(Path(engine.require_ffmpeg()).with_name("ffprobe"))


def put(ctx, role, data, unit, **kw):
    rid = hashlib.sha256(data).hexdigest()[:32]
    p = Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True, provider_id=f"fixture_{role}", request_id=rid)
    rec = ctx.store.put(T, BR, data, p, label=M.FIXTURE)
    return ProviderInput(role=role, unit_id=unit, asset_sha256=rec.sha256, provider_id=f"fixture_{role}",
                         provider_request_id=rid, receipt=str(uuid.uuid4()), **kw)


def brief(fmt, platform, units):
    b = B.build_batch(tenant_id=T, brand_id=BR, seed="media-image", requests=[
        B.BriefRequest(topic="Inflation and your savings", format_key=fmt, platform=platform)]).briefs[0]
    return b.model_copy(update={"units": b.units[:units]})


def pictures(ctx, b):
    out = []
    for i, n in enumerate(x for x in plan_assets(b, max_images=99) if x.role == "artwork" and x.unit_id in {u.unit_id for u in b.units}):
        q = n.width / n.height
        size = (1536, 1024) if q > 1.25 else (1024, 1536) if q < 0.8 else (1024, 1024)
        out.append(put(ctx, "artwork", M.photo(i + 1, size, subject="plant", base=0.45 if "upper third" in n.text else 0.84), n.unit_id))
    return out


def main(out: Path) -> int:
    proof = {"what": "TEST FIXTURE render in the media image, no AI output, no publication", "selfcheck": selfcheck.report()}
    with tempfile.TemporaryDirectory(prefix="bn-proof-") as d:
        ctx = RenderContext(store=LocalAssetStore(Path(d) / "store"), tenant_id=T, brand_id=BR, as_of="2026-12-26T00:00:00.000Z",
                            workdir=Path(d) / "work")
        t = time.monotonic()
        b = brief("social_static", "whatsapp", 1)
        still = P.produce_brief(ctx, b, provider_inputs=pictures(ctx, b))
        (out / "still.png").write_bytes(ctx.store.get(T, BR, still["primary_sha256"]))
        proof["still"] = {"seconds": round(time.monotonic() - t, 1), "fixture": still["fixture"], "synthetic": still["synthetic"],
                          "publish_status": still["publish_status"], "font": still["fonts"]["source"]}
        t = time.monotonic()
        b = brief("faceless_short", "youtube", 1)
        given = pictures(ctx, b)
        for u in b.units:
            text = B.timed_text(u, True)
            wav, words = M.speech(text, wps=len(text.split()) / 4.4)
            given.append(put(ctx, "narration", wav, u.unit_id, words=tuple(words)))
        film = P.produce_brief(ctx, b, provider_inputs=given)
        (out / "clip.mp4").write_bytes(ctx.store.get(T, BR, film["primary_sha256"]))
        proof["clip"] = {"seconds": round(time.monotonic() - t, 1), "fixture": film["fixture"], "synthetic": film["synthetic"],
                         "publish_status": film["publish_status"], "frame": film["video"]["frame"]}
    for name in ("still.png", "clip.mp4"):
        r = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height,pix_fmt,r_frame_rate,"
                            "sample_rate,channels:format=format_name,duration,size", "-of", "json", str(out / name)],
                           capture_output=True, check=True, stdin=subprocess.DEVNULL)
        proof[name] = json.loads(r.stdout)
    peak = Path("/sys/fs/cgroup/memory.peak")
    proof["memory_peak_mb"] = round(int(peak.read_text()) / 2**20) if peak.is_file() else None
    streams = {s["codec_type"]: s for s in proof["clip.mp4"]["streams"]}
    length = float(proof["clip.mp4"]["format"]["duration"])
    proof["ok"] = (proof["selfcheck"]["ok"] and streams.get("video", {}).get("codec_name") == "h264"
                   and streams.get("audio", {}).get("codec_name") == "aac" and 3.0 <= length <= 9.0
                   and all(proof[k]["fixture"] and proof[k]["synthetic"] and proof[k]["publish_status"] == "BLOCKED" for k in ("still", "clip")))
    (out / "proof.json").write_text(json.dumps(proof, indent=1), encoding="utf-8")
    print(json.dumps(proof, indent=1))
    return 0 if proof["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
