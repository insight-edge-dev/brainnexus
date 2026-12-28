"""Batch HTML layer rendering (Mission 41 Lane C, operator-approved beyond RC4; sandbox, pre-T00).

``render_pages`` writes each page's HTML into the job's work directory and runs ``batch_render.js`` once (one Chromium
session for the whole job; the existing compositor launches one browser per image). The renderer blocks every
non-``file:``/``data:`` request, so a page can never fetch anything; ``blocked_requests`` must be 0 (else refused).
Playwright comes from the frontend toolchain the compositor already uses (``render/compositor/renderer``): no new
dependency. Without Node or Playwright the job fails with ``RENDERER_UNAVAILABLE`` (never a silent Pillow fallback).
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_JS = Path(__file__).with_name("batch_render.js")


class RenderUnavailable(RuntimeError):
    code = "RENDERER_UNAVAILABLE"


class RenderFailed(RuntimeError):
    code = "RENDER_FAILED"


@dataclass
class Shot:
    id: str
    layers: list[str] | None = None  # None: everything
    element: str | None = None
    transparent: bool = False
    clip_element: str | None = None
    progress: float | None = None
    step: int | None = None  # 0: without the parts that appear one by one (``data-step``); k: only part k
    hide: str | None = None  # the id of one element to leave out (a picture that moves on its own)

    def as_json(self) -> dict[str, Any]:
        return {"id": self.id, "layers": self.layers, "element": self.element, "transparent": self.transparent,
                "clip_element": self.clip_element, "progress": self.progress, "step": self.step, "hide": self.hide}


@dataclass
class Page:
    id: str
    html: str
    width: int
    height: int
    shots: list[Shot] = field(default_factory=list)


@dataclass
class PageResult:
    id: str
    metrics: dict[str, Any]
    shots: dict[str, dict[str, Any]]

    def png(self, shot_id: str) -> bytes:
        s = self.shots.get(shot_id)
        if not s or not s.get("path"):
            raise KeyError(shot_id)
        return Path(s["path"]).read_bytes()

    def box(self, shot_id: str) -> dict[str, int] | None:
        s = self.shots.get(shot_id)
        return None if not s else s.get("box")


def available() -> bool:
    from brain_nexus.media.render.compositor.renderer import playwright_available

    return playwright_available()


def render_pages(pages: list[Page], work: Path, *, timeout_s: int | None = None) -> dict[str, PageResult]:
    from brain_nexus.media.render.compositor.renderer import _find_node, _node_path

    node = _find_node()
    if not node or not available():
        raise RenderUnavailable("Node.js with Playwright/Chromium is not available on this worker")
    work.mkdir(parents=True, exist_ok=True)
    out_dir = work / "shots"
    out_dir.mkdir(exist_ok=True)
    job = {"out_dir": str(out_dir), "pages": []}
    for p in pages:
        hp = work / f"{p.id}.html"
        hp.write_text(p.html, encoding="utf-8")
        job["pages"].append({"id": p.id, "html": str(hp), "width": p.width, "height": p.height,
                             "shots": [s.as_json() for s in p.shots]})
    jp, rp = work / "job.json", work / "result.json"
    jp.write_text(json.dumps(job), encoding="utf-8")
    n_shots = sum(len(p.shots) for p in pages)
    limit = timeout_s or (60 + 3 * n_shots + 4 * len(pages))
    env = {**os.environ, "NODE_PATH": _node_path()}
    try:
        r = subprocess.run([node, str(_JS), str(jp), str(rp)], capture_output=True, timeout=limit, env=env,
                           cwd=str(_JS.parent), check=False)
    except subprocess.TimeoutExpired as e:
        raise RenderFailed(f"layer renderer exceeded {limit} s") from e
    if not rp.is_file():
        raise RenderFailed("layer renderer wrote no result: " + r.stderr.decode("utf-8", "replace")[:300])
    res = json.loads(rp.read_text(encoding="utf-8"))
    if res.get("fatal"):
        raise RenderFailed(f"layer renderer failed: {res['fatal'][:300]}")
    if int(res.get("blocked_requests") or 0) != 0:
        raise RenderFailed(f"a page attempted {res['blocked_requests']} network request(s); refused")
    out: dict[str, PageResult] = {}
    for pr in res["pages"]:
        if pr.get("error"):
            raise RenderFailed(f"page {pr['id']}: {pr['error'][:300]}")
        out[pr["id"]] = PageResult(id=pr["id"], metrics=pr.get("metrics") or {},
                                   shots={s["id"]: s for s in pr.get("shots", [])})
    return out


__all__ = ["Page", "PageResult", "RenderFailed", "RenderUnavailable", "Shot", "available", "render_pages"]
