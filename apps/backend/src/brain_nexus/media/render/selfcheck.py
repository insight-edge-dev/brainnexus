"""Can this image render? FFmpeg under its licence policy, Node with Playwright, Chromium and the pinned layout font.

    python -m brain_nexus.media.render.selfcheck

One line of JSON; exit 1 when something is missing. The media image runs it at build time (``apps/backend/Dockerfile``), so
an image whose worker would answer RENDERER_UNAVAILABLE is never built. Nothing is stored and nothing is called.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path


def report() -> dict[str, object]:
    from brain_nexus.media.creative import fonts, render
    from brain_nexus.media.render import engine
    from brain_nexus.media.render.compositor.renderer import render_html_to_image

    c = engine.capabilities()
    problems = [] if c.status == "AVAILABLE" else [c.reason]
    problems += [f"FFmpeg has no {f} filter" for f, ok in c.filters.items() if not ok and f != "perspective"]
    problems += [f"FFmpeg cannot decode {d}" for d, ok in c.decoders.items() if not ok]
    face = fonts.resolve("selfcheck")
    problems += face.problems
    if not render.available():
        problems.append("Node.js with Playwright is not available")
    else:
        with tempfile.TemporaryDirectory(prefix="bn-selfcheck-") as d:
            try:
                render_html_to_image("<p>selfcheck</p>", 64, 64, work_dir=Path(d))
            except (OSError, RuntimeError) as e:
                problems.append(f"Chromium does not start: {str(e)[:300]}")
    return {"ok": not problems, "problems": problems, "ffmpeg": c.version, "licence_class": c.licence_class,
            "h264_encoder": c.selected_h264_encoder, "font": face.source}


if __name__ == "__main__":
    r = report()
    print(json.dumps(r))
    sys.exit(0 if r["ok"] else 1)
