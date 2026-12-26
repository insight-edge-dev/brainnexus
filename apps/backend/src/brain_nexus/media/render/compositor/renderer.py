"""HTML-to-image renderer using Playwright (headless Chromium) or Pillow fallback."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Literal

from brain_nexus.config.environment import REPO_ROOT

_SCREENSHOT_JS = Path(__file__).parent / "screenshot.js"
_FRONTEND_DIR = REPO_ROOT / "apps" / "frontend"

def _find_node() -> str | None:
    return shutil.which("node")


def _node_path() -> str:
    """Return NODE_PATH so the screenshot script can find playwright."""
    candidates = [
        _FRONTEND_DIR / "node_modules",
        REPO_ROOT / "node_modules",
    ]
    return os.pathsep.join(str(c) for c in candidates if c.is_dir())


def playwright_available() -> bool:
    node = _find_node()
    if not node:
        return False
    try:
        env = {**os.environ, "NODE_PATH": _node_path()}
        r = subprocess.run([node, "-e", "require('playwright')"], capture_output=True, timeout=10, env=env)
        return r.returncode == 0
    except Exception:
        return False


def render_html_to_image(
    html: str,
    width: int,
    height: int,
    *,
    image_format: Literal["png", "jpeg"] = "png",
    work_dir: Path | None = None,
) -> bytes:
    """Render an HTML string to an image at exact pixel dimensions.

    Uses Playwright/Chromium when available; raises RuntimeError if not.
    The HTML must be a complete standalone page (inline CSS, no external resources
    except system fonts and data: URIs).
    """
    node = _find_node()
    if not node:
        raise RuntimeError("Node.js not found — cannot render HTML to image")

    wd = Path(work_dir).resolve() if work_dir else Path(tempfile.mkdtemp(prefix="bn_compositor_"))
    wd.mkdir(parents=True, exist_ok=True)
    html_path = wd / "page.html"
    out_path = wd / f"output.{image_format}"

    html_path.write_text(html, encoding="utf-8")

    env = {**os.environ, "NODE_PATH": _node_path()}
    try:
        result = subprocess.run(
            [node, str(_SCREENSHOT_JS), str(html_path), str(out_path), str(width), str(height), image_format],
            capture_output=True,
            timeout=30,
            cwd=str(Path(__file__).parent),
            env=env,
        )
        if result.returncode != 0:
            err = result.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"Playwright screenshot failed: {err}")

        if not out_path.exists():
            raise RuntimeError("Screenshot file not created")

        return out_path.read_bytes()
    finally:
        if work_dir is None:
            import shutil as _sh
            _sh.rmtree(wd, ignore_errors=True)


__all__ = ["playwright_available", "render_html_to_image"]
