"""Render one of each local sandbox media artifact from SYNTHETIC inputs (Batch 7 lane C, sandbox, pre-T00).

    python scripts/render_samples.py --out <dir> [--long-ms 8000] [--small]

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
from brain_nexus.media.render import samples  # noqa: E402
from brain_nexus.media.store import LocalAssetStore  # noqa: E402

EXT = {"image/png": "png", "image/jpeg": "jpg", "video/mp4": "mp4", "audio/wav": "wav", "application/x-subrip": "srt",
       "text/vtt": "vtt"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--long-ms", type=int, default=8000, help="duration of the long-form sample (ms)")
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
        "longform_sample": P.render_longform_from_w08(ctx, sb8, cap8, dims=long_dims, max_duration_ms=a.long_ms),
    }
    manifest: dict[str, object] = {"synthetic": True, "publish": "BLOCKED", "bundles": {}}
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
    bad = [n for n, b in bundles.items() if b.status in ("FAILED", "INPUT_INVALID", "RENDERER_UNAVAILABLE")]
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
