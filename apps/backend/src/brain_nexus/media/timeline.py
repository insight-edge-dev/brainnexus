"""Storyboards, scene management, composition manifests and edit pacing (Batch 6 lane D, sandbox, pre-T00).

A ``Storyboard`` is an ordered list of ``Scene`` records (id, duration, narration, visual description, asset slots
by content hash). Scene operations (insert/move/remove/retime) return a new storyboard with a bumped version; any
edit invalidates prior QA (``qa_invalidated``) as W08's exception rule requires. ``composition_manifest`` turns a
storyboard into a deterministic JSON timeline (video/audio/caption tracks with start/end in ms, canonical JSON,
sha256). It is a *manifest*: nothing is rendered or encoded by this module. ``pacing_report`` (A19 C028) measures
the cut rhythm of a timeline against bounded, explicit pacing rules.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

_ID = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$"
_SHA = r"^[0-9a-f]{64}$"


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def sha256_of(obj: Any) -> str:
    return hashlib.sha256(canonical(obj).encode("utf-8")).hexdigest()


class Scene(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    scene_id: str = Field(pattern=_ID)
    duration_ms: int = Field(ge=200, le=600_000)
    narration: str = Field(default="", max_length=2000)
    visual: str = Field(default="", max_length=1000)  # description for a human/approved tool, not a prompt sent
    on_screen_text: str = Field(default="", max_length=200)
    asset_sha256: str | None = Field(default=None, pattern=_SHA)  # a stored asset (media.store) when available
    transition: Literal["cut", "crossfade", "none"] = "cut"


class Storyboard(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    storyboard_id: str = Field(pattern=_ID)
    version: int = Field(default=1, ge=1)
    frame: tuple[int, int]
    fps: int = Field(ge=1, le=120)
    scenes: tuple[Scene, ...] = Field(min_length=1, max_length=400)
    qa_invalidated: bool = False

    @property
    def duration_ms(self) -> int:
        return sum(s.duration_ms for s in self.scenes)


class SceneError(ValueError):
    pass


def _bump(sb: Storyboard, scenes: list[Scene]) -> Storyboard:
    ids = [s.scene_id for s in scenes]
    if len(set(ids)) != len(ids):
        raise SceneError("duplicate scene id")
    if not scenes:
        raise SceneError("a storyboard needs at least one scene")
    return sb.model_copy(update={"scenes": tuple(scenes), "version": sb.version + 1, "qa_invalidated": True})


def insert_scene(sb: Storyboard, scene: Scene, at: int) -> Storyboard:
    s = list(sb.scenes)
    s.insert(max(0, min(at, len(s))), scene)
    return _bump(sb, s)


def remove_scene(sb: Storyboard, scene_id: str) -> Storyboard:
    s = [x for x in sb.scenes if x.scene_id != scene_id]
    if len(s) == len(sb.scenes):
        raise SceneError(f"unknown scene {scene_id}")
    return _bump(sb, s)


def move_scene(sb: Storyboard, scene_id: str, to: int) -> Storyboard:
    s = list(sb.scenes)
    idx = next((i for i, x in enumerate(s) if x.scene_id == scene_id), None)
    if idx is None:
        raise SceneError(f"unknown scene {scene_id}")
    sc = s.pop(idx)
    s.insert(max(0, min(to, len(s))), sc)
    return _bump(sb, s)


def retime_scene(sb: Storyboard, scene_id: str, duration_ms: int) -> Storyboard:
    if not any(x.scene_id == scene_id for x in sb.scenes):
        raise SceneError(f"unknown scene {scene_id}")
    return _bump(sb, [x.model_copy(update={"duration_ms": duration_ms}) if x.scene_id == scene_id else x
                      for x in sb.scenes])


def _frame_round(ms: int, fps: int) -> int:
    """Snap to the nearest frame boundary (deterministic integer arithmetic)."""
    frames = (ms * fps + 500) // 1000
    return (frames * 1000 + fps // 2) // fps


def composition_manifest(sb: Storyboard, *, captions_sha256: str | None = None,
                         voice_sha256: str | None = None, music_sha256: str | None = None) -> dict[str, Any]:
    """Deterministic JSON timeline. The same storyboard and inputs always give the same bytes and digest."""
    t, video, captions = 0, [], []
    for s in sb.scenes:
        end = _frame_round(t + s.duration_ms, sb.fps)
        video.append({"scene_id": s.scene_id, "start_ms": t, "end_ms": end, "asset_sha256": s.asset_sha256,
                      "placeholder": s.asset_sha256 is None, "transition": s.transition})
        if s.on_screen_text:
            captions.append({"scene_id": s.scene_id, "start_ms": t, "end_ms": end, "text": s.on_screen_text})
        t = end
    audio = [{"role": role, "start_ms": 0, "end_ms": t, "asset_sha256": sha, "placeholder": sha is None}
             for role, sha in (("voice", voice_sha256), ("music", music_sha256))]
    body = {"schema": "bn.composition.v1", "storyboard_id": sb.storyboard_id, "storyboard_version": sb.version,
            "frame": {"width": sb.frame[0], "height": sb.frame[1]}, "fps": sb.fps, "duration_ms": t,
            "tracks": {"video": video, "audio": audio, "overlay_text": captions},
            "captions_sha256": captions_sha256,
            "missing_assets": sorted({v["scene_id"] for v in video if v["placeholder"]}
                                     | {a["role"] for a in audio if a["placeholder"] and a["role"] == "voice"}),
            "rendered": False, "render_status": "MANIFEST_ONLY", "synthetic": True}
    return {**body, "manifest_sha256": sha256_of(body)}


def verify_manifest(manifest: dict[str, Any]) -> bool:
    body = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
    return manifest.get("manifest_sha256") == sha256_of(body)


class PacingRules(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    min_shot_ms: int = 800
    max_shot_ms: int = 8000
    hook_max_ms: int = 3000  # the first shot must land within this window
    max_same_length_run: int = 4  # monotone rhythm: this many equal-length shots in a row
    source: str = "sandbox pacing assumption (lane D); pending owner/creative-director verification"


def pacing_report(manifest: dict[str, Any], rules: PacingRules | None = None) -> dict[str, Any]:
    r = rules or PacingRules()
    shots = [v["end_ms"] - v["start_ms"] for v in manifest["tracks"]["video"]]
    issues: list[dict[str, Any]] = []
    for i, d in enumerate(shots):
        sid = manifest["tracks"]["video"][i]["scene_id"]
        if d < r.min_shot_ms:
            issues.append({"scene_id": sid, "issue": "shot_too_short", "duration_ms": d})
        if d > r.max_shot_ms:
            issues.append({"scene_id": sid, "issue": "shot_too_long", "duration_ms": d})
    if shots and shots[0] > r.hook_max_ms:
        issues.append({"scene_id": manifest["tracks"]["video"][0]["scene_id"], "issue": "slow_hook",
                       "duration_ms": shots[0]})
    run = 1
    for i in range(1, len(shots)):
        run = run + 1 if shots[i] == shots[i - 1] else 1
        if run == r.max_same_length_run:
            issues.append({"scene_id": manifest["tracks"]["video"][i]["scene_id"], "issue": "monotone_rhythm",
                           "duration_ms": shots[i]})
    dur = manifest["duration_ms"] or 1
    return {"manifest_sha256": manifest["manifest_sha256"], "shots": len(shots),
            "cuts_per_minute": round(max(0, len(shots) - 1) * 60000 / dur, 2),
            "mean_shot_ms": round(sum(shots) / len(shots), 1) if shots else None,
            "min_shot_ms": min(shots) if shots else None, "max_shot_ms": max(shots) if shots else None,
            "issues": issues, "verdict": "NEEDS_EDIT" if issues else "PACING_OK", "rules": r.model_dump()}


def transform_spec(sb: Storyboard, *, frame: tuple[int, int], fps: int, max_duration_ms: int,
                   target_id: str) -> tuple[Storyboard, list[str]]:
    """Creative-spec transformation: re-target a storyboard to another frame/fps/duration bound.

    Scenes are kept in order; when the total exceeds ``max_duration_ms`` trailing scenes are dropped (never
    silently time-compressed) and the drop is reported. Assets bound to the old frame are unbound (a new export is
    required: "format mismatch -> export new version")."""
    notes: list[str] = []
    kept: list[Scene] = []
    t = 0
    for s in sb.scenes:
        if t + s.duration_ms > max_duration_ms:
            notes.append(f"dropped scene {s.scene_id} (exceeds {max_duration_ms}ms)")
            continue
        t += s.duration_ms
        kept.append(s.model_copy(update={"asset_sha256": None}) if (frame != sb.frame and s.asset_sha256) else s)
    if frame != sb.frame:
        notes.append(f"frame {sb.frame[0]}x{sb.frame[1]} -> {frame[0]}x{frame[1]}: bound assets need a new export")
    if not kept:
        raise SceneError("no scene fits the target duration")
    out = Storyboard(storyboard_id=target_id, version=1, frame=frame, fps=fps, scenes=tuple(kept),
                     qa_invalidated=True)
    return out, notes


__all__ = ["PacingRules", "Scene", "SceneError", "Storyboard", "canonical", "composition_manifest", "insert_scene",
           "move_scene", "pacing_report", "remove_scene", "retime_scene", "sha256_of", "transform_spec",
           "verify_manifest"]
