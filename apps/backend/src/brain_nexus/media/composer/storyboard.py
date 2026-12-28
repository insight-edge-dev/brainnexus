"""Script -> storyboard conversion (Mission 39 lane F; sandbox, pre-T00).

Deterministic structure from a VALIDATED production script (no LLM, no randomness): the same script, format and
narration timings always give byte-identical storyboard JSON and the same ``storyboard_sha256``.

* One scene per script section, kind chosen by the section kind (``chart`` -> bar/line chart build-up, ``quote`` ->
  quote card, ``presenter`` -> presenter clip with a lower third, everything else -> kinetic text), plus an intro
  (title) and an outro (CTA) when the format is a video.
* Each scene gets a **duration budget**: the narration length (MEASURED duration when the caller passes narration
  timings, else the sandbox narration pace ``WORDS_PER_SECOND`` / caption reading pace) plus fixed lead-in / tail
  padding, never below the scene kind's minimum (charts need time to build). Budgets are frame-snapped.
* The total must fit the format: above the maximum the conversion is REFUSED (``SCRIPT_TOO_LONG_FOR_FORMAT``; never
  silently truncated or time-compressed); below the minimum it is REFUSED (``SCRIPT_TOO_SHORT_FOR_FORMAT``).
* Transitions are chosen by rule from the scene kinds (first scene: cut).
* Chart data must carry a source reference (approved knowledge / claim id) and may not depict prices or tickers
  (``skills_creative.IMAGERY_PROHIBITED``): such a chart is refused (``CHART_PROHIBITED_IMAGERY``).
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from brain_nexus.media.composer.spec import FormatSpec

_REF = r"^[A-Za-z0-9][A-Za-z0-9._:/#=-]{1,200}$"
SectionKind = Literal["hook", "point", "chart", "quote", "presenter", "cta", "disclosure"]
SceneKind = Literal["intro", "kinetic_text", "bar_chart", "line_chart", "quote", "presenter", "outro"]
Transition = Literal["cut", "fade", "slideleft", "wipeleft", "dissolve"]
LEAD_IN_MS = 200
TAIL_MS = 350
TRANSITION_MS = 400
MIN_SCENE_MS = {"intro": 1500, "kinetic_text": 1500, "bar_chart": 2500, "line_chart": 2500, "quote": 2000,
                "presenter": 1500, "outro": 1800}
INTRO_MS = 1800
OUTRO_MS = 2200
READING_CPS = 15.0
_PROHIBITED_CHART = re.compile(r"\b(price|prices|ticker|stock price|share price|nav|returns? of|profit|"
                               r"multibagger|target price|buy|sell)\b", re.I)


class StoryboardError(ValueError):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code, self.message, self.details = code, message, details or {}


class ChartData(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["bar", "line"] = "bar"
    title: str = Field(min_length=1, max_length=80)
    labels: tuple[str, ...] = Field(min_length=2, max_length=12)
    values: tuple[float, ...] = Field(min_length=2, max_length=12)
    unit: str = Field(default="", max_length=12)
    source_ref: str = Field(pattern=_REF)  # approved knowledge / claim reference: no chart without a source

    @model_validator(mode="after")
    def _shape(self) -> "ChartData":
        if len(self.labels) != len(self.values):
            raise ValueError("chart labels and values must have the same length")
        if any(v < 0 or v != v or v > 1e12 for v in self.values):
            raise ValueError("chart values must be finite and non-negative")
        if any(len(x) > 24 for x in self.labels):
            raise ValueError("chart labels are at most 24 characters")
        return self


class ScriptSection(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: SectionKind
    text: str = Field(min_length=1, max_length=1500)  # narration (spoken) text
    heading: str = Field(default="", max_length=80)
    on_screen: str | None = Field(default=None, max_length=200)  # default: the narration text
    chart: ChartData | None = None
    speaker: str = Field(default="", max_length=60)  # presenter / quote lower-third name
    speaker_title: str = Field(default="", max_length=60)
    source_refs: tuple[str, ...] = Field(default=(), max_length=20)

    @model_validator(mode="after")
    def _chart(self) -> "ScriptSection":
        if self.kind == "chart" and self.chart is None:
            raise ValueError("a chart section needs chart data")
        if self.kind != "chart" and self.chart is not None:
            raise ValueError("chart data is only allowed on a chart section")
        for r in self.source_refs:
            if not re.match(_REF, r):
                raise ValueError("source_refs must be reference ids")
        return self


class ProductionScript(BaseModel):
    """A script that already passed the run's script / claims / compliance gates (the caller asserts it)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    script_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
    title: str = Field(min_length=1, max_length=100)
    subtitle: str = Field(default="", max_length=120)
    brand_name: str = Field(default="", max_length=60)
    language: str = Field(default="en", pattern=r"^[a-z]{2}(-[A-Z]{2})?$")
    sections: tuple[ScriptSection, ...] = Field(min_length=1, max_length=60)
    cta: str = Field(default="", max_length=120)
    source_refs: tuple[str, ...] = Field(default=(), max_length=40)  # memory chunk / approval / consent ids
    words_per_second: float = Field(default=2.5, ge=1.5, le=4.0)

    def sha256(self) -> str:
        return hashlib.sha256(json.dumps(self.model_dump(mode="json"), sort_keys=True,
                                         separators=(",", ":")).encode()).hexdigest()


class StoryScene(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    scene_id: str
    index: int
    kind: SceneKind
    start_ms: int
    duration_ms: int
    narration: str
    narration_start_ms: int | None  # absolute start of the narration inside the timeline (None: no narration)
    narration_ms: int  # narration duration (measured when narration timings were given)
    narration_measured: bool
    section_index: int | None
    heading: str
    on_screen: str
    chart: ChartData | None = None
    speaker: str = ""
    speaker_title: str = ""
    transition_in: Transition
    transition_ms: int
    source_refs: tuple[str, ...] = ()


class ProductionStoryboard(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_id: Literal["bn.production_storyboard.v1"] = "bn.production_storyboard.v1"
    format_key: str
    script_id: str
    script_sha256: str
    title: str
    language: str
    frame: tuple[int, int]
    fps: int
    duration_ms: int
    scenes: tuple[StoryScene, ...]
    narration_aligned: bool  # every narrated scene was budgeted from a MEASURED narration duration
    source_refs: tuple[str, ...]
    storyboard_sha256: str = ""

    def body(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude={"storyboard_sha256"})


def _digest(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
                          .encode("utf-8")).hexdigest()


def _snap(ms: int, fps: int) -> int:
    frames = max(1, (ms * fps + 999) // 1000)  # round UP to a whole frame (a budget never shrinks)
    return (frames * 1000 + fps - 1) // fps


def estimate_narration_ms(text: str, words_per_second: float) -> int:
    """Sandbox narration estimate: the slower of speech pace and caption reading pace (W09 rule)."""
    words = len(text.split())
    return int(round(max(words / words_per_second, len(text) / READING_CPS) * 1000))


def _scene_kind(sec: ScriptSection) -> SceneKind:
    if sec.kind == "chart":
        return "line_chart" if sec.chart and sec.chart.kind == "line" else "bar_chart"
    if sec.kind == "quote":
        return "quote"
    if sec.kind == "presenter":
        return "presenter"
    return "kinetic_text"


def _transition(prev: SceneKind | None, kind: SceneKind) -> Transition:
    if prev is None:
        return "cut"
    if kind in ("bar_chart", "line_chart"):
        return "fade"
    if kind == "quote":
        return "dissolve"
    if kind == "outro":
        return "fade"
    if prev == "intro":
        return "wipeleft"
    return "slideleft" if kind == "kinetic_text" else "fade"


def check_chart(chart: ChartData) -> None:
    text = " ".join((chart.title, chart.unit, *chart.labels))
    if _PROHIBITED_CHART.search(text):
        raise StoryboardError("CHART_PROHIBITED_IMAGERY", "charts of prices, tickers, profits or trade calls are "
                              "prohibited imagery (skills_creative.IMAGERY_PROHIBITED)", {"title": chart.title})


def build_storyboard(script: ProductionScript, spec: FormatSpec, *, narration_ms: dict[int, int] | None = None,
                     frame: tuple[int, int] | None = None, fps: int | None = None, intro: bool = True,
                     outro: bool = True, cuts: bool = False, closing_ms: int = 0) -> ProductionStoryboard:
    """Deterministic storyboard for a video format. ``narration_ms`` maps section index -> MEASURED narration length
    (e.g. ElevenLabs narration durations from lane E, probed with FFmpeg); missing sections are estimated.
    ``closing_ms``: how much longer the last scene stands after its last word, so that a closing card can be read; it never
    takes the piece over the format's maximum."""
    if spec.kind != "video":
        raise StoryboardError("FORMAT_NOT_VIDEO", f"{spec.key} is a {spec.kind} format (no storyboard timeline)")
    w, h = frame or (int(spec.width or 0), int(spec.height or 0))
    if w <= 0 or h <= 0 or w % 2 or h % 2:
        raise StoryboardError("FRAME_INVALID", "the frame needs positive even dimensions")
    fr = int(fps or spec.fps or 30)
    measured = dict(narration_ms or {})
    for k, v in measured.items():
        if not (isinstance(k, int) and 0 <= k < len(script.sections)) or not 1 <= int(v) <= 600_000:
            raise StoryboardError("NARRATION_TIMING_INVALID", "narration timings map a section index to 1..600000 ms")
    for sec in script.sections:
        if sec.chart is not None:
            check_chart(sec.chart)
    if spec.presenter and not any(s.kind == "presenter" for s in script.sections):
        raise StoryboardError("PRESENTER_SECTION_MISSING", f"{spec.key} needs at least one presenter section")
    plan: list[dict[str, Any]] = []
    if intro:
        plan.append({"kind": "intro", "section_index": None, "narration": "", "heading": script.title,
                     "on_screen": script.subtitle or script.brand_name, "n_ms": 0, "measured": False,
                     "budget": INTRO_MS, "refs": ()})
    for i, sec in enumerate(script.sections):
        kind = _scene_kind(sec)
        n_ms = int(measured[i]) if i in measured else estimate_narration_ms(sec.text, script.words_per_second)
        budget = max(MIN_SCENE_MS[kind], LEAD_IN_MS + n_ms + TAIL_MS)
        plan.append({"kind": kind, "section_index": i, "narration": sec.text, "heading": sec.heading,
                     "on_screen": sec.on_screen if sec.on_screen is not None else sec.text, "n_ms": n_ms,
                     "measured": i in measured, "budget": budget, "chart": sec.chart, "speaker": sec.speaker,
                     "speaker_title": sec.speaker_title, "refs": sec.source_refs})
    if outro:
        plan.append({"kind": "outro", "section_index": None, "narration": "", "heading": script.cta or script.title,
                     "on_screen": script.brand_name, "n_ms": 0, "measured": False, "budget": OUTRO_MS, "refs": ()})
    if closing_ms and plan:
        room = closing_ms if spec.max_duration_ms is None else spec.max_duration_ms - sum(_snap(int(p["budget"]), fr) for p in plan) - 100
        plan[-1]["budget"] += max(0, min(closing_ms, room))
    scenes: list[StoryScene] = []
    t, prev = 0, None
    for i, p in enumerate(plan):
        dur = _snap(int(p["budget"]), fr)
        tr = "cut" if cuts else _transition(prev, p["kind"])
        trm = 0 if tr == "cut" else min(TRANSITION_MS, dur // 3)
        n_start = (t + LEAD_IN_MS) if p["narration"] else None
        scenes.append(StoryScene(scene_id=f"s{i + 1:02d}-{p['kind']}", index=i, kind=p["kind"], start_ms=t,
                                 duration_ms=dur, narration=p["narration"], narration_start_ms=n_start,
                                 narration_ms=int(p["n_ms"]), narration_measured=bool(p["measured"]),
                                 section_index=p["section_index"], heading=p["heading"], on_screen=p["on_screen"],
                                 chart=p.get("chart"), speaker=p.get("speaker", ""),
                                 speaker_title=p.get("speaker_title", ""), transition_in=tr, transition_ms=trm,
                                 source_refs=tuple(p["refs"])))
        t += dur
        prev = p["kind"]
    if spec.max_duration_ms is not None and t > spec.max_duration_ms:
        raise StoryboardError("SCRIPT_TOO_LONG_FOR_FORMAT", f"storyboard {t} ms exceeds the {spec.key} maximum "
                              f"{spec.max_duration_ms} ms (never truncated; shorten the script)",
                              {"duration_ms": t, "max_duration_ms": spec.max_duration_ms})
    if spec.min_duration_ms is not None and t < spec.min_duration_ms:
        raise StoryboardError("SCRIPT_TOO_SHORT_FOR_FORMAT", f"storyboard {t} ms is below the {spec.key} minimum "
                              f"{spec.min_duration_ms} ms", {"duration_ms": t, "min_duration_ms": spec.min_duration_ms})
    narrated = [s for s in scenes if s.narration]
    refs = tuple(dict.fromkeys([*script.source_refs, *(r for s in scenes for r in s.source_refs),
                                *(s.chart.source_ref for s in scenes if s.chart)]))
    sb = ProductionStoryboard(format_key=spec.key, script_id=script.script_id, script_sha256=script.sha256(),
                              title=script.title, language=script.language, frame=(w, h), fps=fr, duration_ms=t,
                              scenes=tuple(scenes), narration_aligned=bool(narrated) and all(
                                  s.narration_measured for s in narrated), source_refs=refs)
    return sb.model_copy(update={"storyboard_sha256": _digest(sb.body())})


def verify_storyboard(sb: ProductionStoryboard) -> bool:
    return sb.storyboard_sha256 == _digest(sb.body())


def to_timeline_storyboard(sb: ProductionStoryboard) -> Any:
    """The same scenes as a ``media.timeline.Storyboard`` (pacing report / composition manifest)."""
    from brain_nexus.media import timeline

    return timeline.Storyboard(storyboard_id=f"psb-{sb.storyboard_sha256[:16]}", frame=sb.frame, fps=sb.fps,
                               scenes=tuple(timeline.Scene(scene_id=s.scene_id, duration_ms=s.duration_ms,
                                                           narration=s.narration[:2000], on_screen_text=s.on_screen[:200],
                                                           transition="cut" if s.transition_in == "cut"
                                                           else "crossfade") for s in sb.scenes))


__all__ = ["ChartData", "LEAD_IN_MS", "MIN_SCENE_MS", "ProductionScript", "ProductionStoryboard", "ScriptSection",
           "StoryScene", "StoryboardError", "TAIL_MS", "TRANSITION_MS", "build_storyboard", "check_chart",
           "estimate_narration_ms", "to_timeline_storyboard", "verify_storyboard"]
