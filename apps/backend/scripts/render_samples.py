"""Render one of each local sandbox media artifact from SYNTHETIC inputs (Batch 7 lane C, sandbox, pre-T00).

    python scripts/render_samples.py --out <dir> [--long-ms N] [--small] [--no-slideshow]

Batch 8 lane C: renders the full synthetic demonstration set (WhatsApp W06 + W12 static, W10 static, W10 carousel
with slideshow, YouTube Shorts, FULL-LENGTH long-form unless ``--long-ms`` asks for a sample, thumbnails, voiceover
preparation) and writes ``verification.json``: every file re-read, sha256 recomputed, measured with ``ffmpeg -i``
(video/audio) or Pillow (images), and checked for dimensions, codecs, duration and audio-track presence.

Writes into ``<dir>`` (never the repository): static PNG + JPEG creative (WhatsApp dims), a W10 slide, 16:9 and 9:16
thumbnails, a YouTube Shorts MP4 (9:16) and a short long-form sample MP4 (16:9), SRT/VTT sidecars, poster PNG and
low-res preview MP4, plus ``manifest.json`` with sha256, dims, duration, codecs, provenance and the rights decision of
each file. Assets are also kept in a content-addressed store under ``<dir>/store``. Everything is synthetic, publish
BLOCKED, and no provider is called.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("BN_CONFIG_FILES", "0")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from brain_nexus.media.render import pipelines as P  # noqa: E402
from brain_nexus.media.render import production as X  # noqa: E402  (Batch 8 lane C)
from brain_nexus.media.render import production_b9 as X9  # noqa: E402  (Batch 9 lane 4)
from brain_nexus.media.render import engine as E  # noqa: E402  (Batch 9 lane 4)
from brain_nexus.media.render import samples  # noqa: E402
from brain_nexus.media.store import LocalAssetStore  # noqa: E402

EXT = {"image/png": "png", "image/jpeg": "jpg", "video/mp4": "mp4", "audio/wav": "wav", "application/x-subrip": "srt",
       "text/vtt": "vtt", "application/json": "json"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--long-ms", type=int, default=None, help="render a long-form SAMPLE of N ms (default: full)")
    ap.add_argument("--no-slideshow", action="store_true", help="skip the carousel slideshow MP4")
    ap.add_argument("--small", action="store_true", help="render videos at 1/4 size (faster)")
    a = ap.parse_args()
    out: Path = a.out.resolve()
    repo = Path(__file__).resolve().parents[3]
    if out == repo or repo in out.parents:
        print("refusing to write inside the repository; choose an external --out directory", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)
    store = LocalAssetStore(out / "store")
    ctx = P.RenderContext(store=store, tenant_id="sandbox-tenant", brand_id="sandbox-brand",
                          as_of="2026-12-20T00:00:00Z", recorded_by="scripts/render_samples.py")
    sb9, cap9, cover9 = samples.w09_outputs()
    sb8, cap8, cover8 = samples.w08_outputs()
    short_dims = (270, 480) if a.small else None
    long_dims = (480, 270) if a.small else None
    bundles = {
        "static_png": P.render_static_creative(ctx, headline="Compound interest",
                                               body="Interest is added to the balance each period.",
                                               footer="Educational content only. Not financial advice."),
        "static_jpeg": P.render_static_creative(ctx, headline="Compound interest", body="Time matters.",
                                                footer="Educational content only.", image_format="jpeg"),
        "w10_design": P.render_w10_design(ctx, samples.w10_design()),
        "thumbnail_16x9": P.render_thumbnail_from_cover(ctx, cover8, fmt="long_video", workflow_id="W08"),
        "thumbnail_9x16": P.render_thumbnail_from_cover(ctx, cover9, fmt="short_video", workflow_id="W09"),
        "shorts": P.render_short_from_w09(ctx, sb9, cap9, dims=short_dims),
        ("longform_sample" if a.long_ms else "longform"): P.render_longform_from_w08(
            ctx, sb8, cap8, dims=long_dims, max_duration_ms=a.long_ms),
        # Batch 8 lane C: the rest of the demonstration set
        "whatsapp_w06": X.render_w06_static(ctx, headline="Compound interest",
                                            body="Interest is added to the balance each period.",
                                            footer="Educational content only. Not financial advice."),
        "whatsapp_w12": P.render_static_creative(ctx, headline="Compound interest", body="Time matters.",
                                                 footer="Educational content only.", workflow_id="W12"),
        "carousel": X.render_carousel(ctx, samples.w10_design("carousel"), slideshow=not a.no_slideshow,
                                      slide_ms=2000, dims=(540, 540) if a.small else None),
        "voiceover": X.prepare_voiceover(ctx, segments=X.segments_from_shots(sb9.shots), workflow_id="W09",
                                         task_id="vo-demo-w09"),
    }
    # Batch 9 lane 4: a template thumbnail composed over a stored (locally rendered, synthetic) image. No provider
    # sample is produced here: a locally made file is never labelled provider-generated.
    base = next(x for x in bundles["static_png"].assets if x.role == "static_creative").asset_sha256
    bundles["thumbnail_template"] = X9.compose_thumbnail(ctx, headline="Compound interest", variant="16:9",
                                                         base_sha256=base)
    manifest: dict[str, object] = {"synthetic": True, "publish": "BLOCKED", "bundles": {},
                                   "renderer_capabilities": E.capabilities().model_dump(mode="json")}
    for name, b in bundles.items():
        files = []
        for asset in b.assets:
            ext = EXT.get(asset.mime_type, "bin")
            fn = f"{name}__{asset.role}.{ext}"
            (out / fn).write_bytes(store.get(ctx.tenant_id, ctx.brand_id, asset.asset_sha256))
            files.append({"file": fn, **asset.model_dump(mode="json")})
        manifest["bundles"][name] = {"status": b.status, "reason": b.reason, "profile_id": b.profile_id,  # type: ignore[index]
                                     "profile_status": b.profile_status, "files": files,
                                     "capability_runs": [r.model_dump(mode="json", exclude={"output"})
                                                         for r in b.capability_runs]}
        print(f"{name:16s} {b.status:22s} {', '.join(f['file'] for f in files)}")
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    ver = verify(out, manifest)
    (out / "verification.json").write_text(json.dumps(ver, indent=2, sort_keys=True), encoding="utf-8")
    print(f"verification: {ver['files_ok']}/{ver['files']} files OK -> {out / 'verification.json'}")
    bad = [n for n, b in bundles.items() if b.status in ("FAILED", "INPUT_INVALID", "RENDERER_UNAVAILABLE")]
    return 1 if bad or ver["files_ok"] != ver["files"] else 0


def verify(out: Path, manifest: dict) -> dict:
    """Re-read every written file: sha256, then Pillow (images) / ffmpeg -i (video, audio) against the manifest."""
    import hashlib
    import io

    from PIL import Image

    from brain_nexus.media.render import engine

    rows, ok_n = [], 0
    for name, b in manifest["bundles"].items():  # type: ignore[union-attr]
        for f in b["files"]:
            p = out / f["file"]
            data = p.read_bytes()
            r: dict = {"bundle": name, "file": f["file"], "mime_type": f["mime_type"],
                       "sha256_ok": hashlib.sha256(data).hexdigest() == f["asset_sha256"], "issues": []}
            if f["mime_type"].startswith("image/"):
                im = Image.open(io.BytesIO(data))
                im.verify()
                r.update(measured={"width": im.width, "height": im.height, "format": im.format})
                if (im.width, im.height) != (f["width"], f["height"]):
                    r["issues"].append("dimensions differ from the manifest")
            elif f["mime_type"] in ("video/mp4", "audio/wav") and engine.ffmpeg_path() is not None:
                pi = engine.probe(p)
                r.update(measured=pi.model_dump())
                if f["mime_type"] == "video/mp4":
                    if (pi.width, pi.height) != (f["width"], f["height"]):
                        r["issues"].append("dimensions differ from the manifest")
                    if pi.video_codec != "h264" or pi.pix_fmt != "yuv420p":
                        r["issues"].append("video is not H.264 yuv420p")
                    if pi.audio_codec != "aac":
                        r["issues"].append("no AAC audio track")
                if pi.duration_ms is None or f["duration_ms"] is None or abs(pi.duration_ms - f["duration_ms"]) > 100:
                    r["issues"].append("duration differs from the manifest")
            r["ok"] = r["sha256_ok"] and not r["issues"]
            ok_n += r["ok"]
            rows.append(r)
    return {"synthetic": True, "publish": "BLOCKED", "files": len(rows), "files_ok": ok_n,
            "bundle_status": {n: b["status"] for n, b in manifest["bundles"].items()},  # type: ignore[union-attr]
            "measured_with": "sha256 + Pillow + ffmpeg -i (bundled dev-only FFmpeg)", "items": rows}


if __name__ == "__main__":
    raise SystemExit(main())
