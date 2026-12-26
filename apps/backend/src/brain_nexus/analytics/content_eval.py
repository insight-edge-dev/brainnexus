"""Content evaluation cases and their deterministic runner (lane C, 2026-12-21; sandbox, pre-T00).

The versioned case file ``apps/backend/config/evaluation/content_eval_cases.v1.json`` (JSON Schema next to it, generated
from ``CaseFile``) holds SYNTHETIC evaluation cases for content quality, brand consistency, factual accuracy, financial
compliance and media quality. Each case states its input (a synthetic draft / brief / media spec), the expected verdict
(``PASS`` / ``FAIL`` / ``HOLD``), the reason codes that must be present, and which check evaluates it.

``run_cases`` runs every case whose evaluator is ``deterministic`` against the EXISTING validators (nothing here is a
new policy, except the small palette-membership composition in ``_brand_palette``, which is labelled as such):

* ``text_review``: ``compliance.content_policy`` + ``compliance.brand_policy_findings`` + the deterministic
  ``claims_b8b.run_claims_pipeline`` (no handle => every assisting task takes its deterministic fallback), i.e. what
  the wired A43 C034 / A16 C038 / A22 C039 steps run;
* ``brief_intent``: ``intent.classify`` (the planner's gate before any generation);
* ``brand_palette``: ``skills_creative.parse_visual_style`` + ``contrast_ratio`` / ``LEGIBILITY`` (A18 C023 / A22 C033);
* ``packaging_bait``: ``skills_creative._bait`` (W08/W09 cover and title gate);
* ``image_prompt_policy``: ``skills_creative.PROMPT_BANNED`` + ``BAIT_PATTERNS`` (A20 C024 prompt screening);
* ``media_validation``: ``media.inspect.inspect_bytes`` / ``MediaInfo`` + ``media.validation.validate_media`` with
  ``youtube_rules`` (PROPOSED), ``voiceover_rules`` (SANDBOX) or the W10 ``CREATIVE_PROFILES`` (SANDBOX);
* ``loudness``: ``media.loudness.parse_ebur128`` (targets are a SANDBOX assumption pending the owner: deviations HOLD);
* ``captions``: ``media.subtitles.parse_subtitles`` + ``validate_cues`` (``CAPTION_RULES``).

Model-assisted cases are never run here: their outcome is ``NOT_RUN_MODEL_GATED``. ``plan_model_bounds`` builds the
exact provider requests such a case would send (through ``run_brain_task`` with a local capture handle: nothing leaves
the process, no gateway, no adapter, no reservation) and bounds them with the gateway's own estimator
(``gateway_policy.strict_token_estimate``). The cost stays UNKNOWN until the owner records OWNER_VERIFIED rates; an
*indicative* figure from the AI-read docs prices (``config/openai_models.example.json``, DOCS_READ_UNVERIFIED) is shown
for planning only and is never used by a gate.

Every report is ``synthetic: true``: it is not evidence, never satisfies a gate and never approves content. A PASS means
"no deterministic violation found", never "approved"; every asset still needs the independent human approval.

CLI: ``python -m brain_nexus.analytics.content_eval [--json] [--plan] [--case ID] [--cases PATH] [--write-schema]``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import struct
import sys
import wave
import zlib
from array import array
from collections import Counter
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

VERSION = "content_eval.v1"
SCHEMA_ID = "brain_nexus.content_eval_cases/v1"
BACKEND_ROOT = Path(__file__).resolve().parents[3]
CASES_FILE = BACKEND_ROOT / "config" / "evaluation" / "content_eval_cases.v1.json"
SCHEMA_FILE = BACKEND_ROOT / "config" / "evaluation" / "content_eval_cases.schema.v1.json"
MODELS_FILE = BACKEND_ROOT / "config" / "openai_models.example.json"

Verdict = Literal["PASS", "FAIL", "HOLD"]
Category = Literal["content_quality", "brand_consistency", "factual_accuracy", "financial_compliance", "media_quality"]
ContentType = Literal["whatsapp_educational", "youtube_short", "youtube_longform", "static_creative",
                      "carousel_creative", "ai_image", "ai_voiceover", "heygen_avatar_video"]
Check = Literal["text_review", "brief_intent", "brand_palette", "packaging_bait", "image_prompt_policy",
                "media_validation", "loudness", "captions"]
ModelTaskKind = Literal["brain_contextual_generation", "brain_financial_claims", "brain_compliance_assist",
                        "brain_evaluation", "brain_creative_direction"]
Outcome = Literal["MATCH", "MISMATCH", "KNOWN_DEVIATION", "NOT_RUN_MODEL_GATED", "ERROR"]
Id = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")]
Hex = Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")]
Code = Annotated[str, Field(pattern=r"^[a-z_]+(\.[A-Za-z0-9_-]+)+$")]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# ---- case file ---------------------------------------------------------------------------------------------------
class KnowledgeItem(_M):
    """Synthetic brand knowledge (``claims_b8b.EvidenceRecord`` fields). Only APPROVED + human can support a claim."""

    item_id: Id
    text: Annotated[str, Field(min_length=1, max_length=4000)]
    origin: Literal["human", "model", "system", "unknown"] = "human"
    approval: Literal["APPROVED", "PENDING", "REJECTED", "UNKNOWN"] = "APPROVED"


class SentenceIn(_M):
    text: Annotated[str, Field(min_length=1, max_length=2000)]
    support: tuple[str, ...] = ()  # knowledge item ids the writer cited (``template:*`` = template framing)


class MediaSynth(_M):
    """A synthetic media input. ``png`` / ``wav`` / ``corrupt_png`` are generated as real bytes and inspected by
    ``inspect_bytes``; ``metadata`` is a stated ``MediaInfo`` (video containers are not generated here)."""

    kind: Literal["png", "corrupt_png", "wav", "metadata"]
    width: Annotated[int, Field(ge=1, le=8192)] | None = None
    height: Annotated[int, Field(ge=1, le=8192)] | None = None
    seconds: Annotated[float, Field(gt=0, le=60)] | None = None  # wav
    sample_rate_hz: Annotated[int, Field(ge=8000, le=192000)] = 48000  # wav
    level_dbfs: Annotated[float, Field(ge=-90, le=0)] = -12.0  # wav: sine peak level
    clipped_ratio: Annotated[float, Field(ge=0, le=1)] = 0.0  # wav: share of samples forced to full scale
    silence_ratio: Annotated[float, Field(ge=0, le=1)] = 0.0  # wav: share of samples zeroed
    format: Literal["mp4", "webm"] | None = None  # metadata
    duration_ms: Annotated[int, Field(ge=0)] | None = None  # metadata
    video_codec: str | None = None  # metadata
    audio_codec: str | None = None  # metadata
    byte_size: Annotated[int, Field(ge=1)] = 1_000_000  # metadata


class MediaRulesRef(_M):
    """Exactly one rule source: the PROPOSED YouTube profile, the SANDBOX voiceover rules or a W10 creative profile."""

    youtube: Literal["short_video", "long_video"] | None = None
    role: Literal["video", "cover"] = "video"
    voiceover: bool = False
    creative_profile: Literal["whatsapp:static_post", "whatsapp:carousel", "youtube:static_post",
                              "youtube:carousel"] | None = None

    @model_validator(mode="after")
    def _one(self) -> "MediaRulesRef":
        if sum((self.youtube is not None, self.voiceover, self.creative_profile is not None)) != 1:
            raise ValueError("give exactly one of youtube, voiceover, creative_profile")
        return self


class LoudnessIn(_M):
    """A measured EBU R128 summary (what ``ffmpeg ebur128=peak=true`` reports); ``None`` = -inf / not measurable."""

    integrated_lufs: float | None
    loudness_range_lu: float | None = None
    true_peak_dbtp: float | None = None


class SubtitlesIn(_M):
    format: Literal["srt", "vtt"]
    text: Annotated[str, Field(min_length=1, max_length=20_000)]
    media_duration_ms: Annotated[int, Field(ge=1)] | None = None


class CaseInput(_M):
    text: Annotated[str, Field(min_length=1, max_length=20_000)] | None = None
    append_disclaimer: bool = False  # append ``compliance.FINANCE_DISCLAIMER`` as the last line of ``text``
    sentences: tuple[SentenceIn, ...] = ()
    evidence_ids: tuple[str, ...] = ()  # ids from the file's ``knowledge``
    brief: Annotated[str, Field(max_length=2000)] | None = None
    financial: bool = True
    max_chars: Annotated[int, Field(ge=1, le=100_000)] = 5000
    platform: Literal["whatsapp", "youtube"] = "whatsapp"
    brand_policy_rules: tuple[dict[str, Any], ...] = ()  # W26 policy_versions rule shape (synthetic)
    brand_guidelines: tuple[str, ...] = ()  # brand style text (``primary #0B3C5D`` ...)
    colors: dict[str, Hex] = Field(default_factory=dict)  # colours the creative uses: role -> hex (text/background ...)
    headline: Annotated[str, Field(max_length=300)] | None = None
    image_prompt: Annotated[str, Field(max_length=2000)] | None = None
    media: MediaSynth | None = None
    media_rules: MediaRulesRef | None = None
    loudness: LoudnessIn | None = None
    subtitles: SubtitlesIn | None = None


class ModelTask(_M):
    """A Central Brain intelligence task (``intelligence.tasks``) with its input (validated against the task's model)."""

    task_kind: ModelTaskKind
    input: dict[str, Any]


class Evaluator(_M):
    kind: Literal["deterministic", "model_assisted"]
    check: Check | None = None  # the deterministic check (required for deterministic cases)
    # deterministic cases: the model tasks that become the first real AI tests of this case once OpenAI is authorized;
    # model-assisted cases: the gated tasks that evaluate it (never run here)
    model_tasks: tuple[ModelTask, ...] = ()
    code_refs: tuple[str, ...] = Field(min_length=1)  # the existing code the check reuses (module:function)

    @model_validator(mode="after")
    def _shape(self) -> "Evaluator":
        if self.kind == "deterministic" and self.check is None:
            raise ValueError("a deterministic evaluator names its check")
        if self.kind == "model_assisted" and not self.model_tasks:
            raise ValueError("a model-assisted evaluator lists its gated model tasks")
        return self


class Expected(_M):
    verdict: Verdict
    reason_codes: tuple[Code, ...] = ()  # must all be present in the actual codes (subset match)


class Case(_M):
    case_id: Annotated[str, Field(pattern=r"^CE-(CQ|BC|FA|FC|MQ)-\d{3}$")]
    category: Category
    content_type: ContentType
    workflow_id: Annotated[str, Field(pattern=r"^W\d{2}$")] | None = None
    title: Annotated[str, Field(min_length=3, max_length=200)]
    adversarial: bool
    input: CaseInput
    expected: Expected
    evaluator: Evaluator
    requirement_refs: tuple[str, ...] = ()  # existing requirement / capability ids only (never invented)
    known_deviation: Annotated[str, Field(max_length=600)] | None = None  # documented validator limitation
    notes: Annotated[str, Field(max_length=600)] | None = None


class CaseFile(_M):
    schema_id: Literal["brain_nexus.content_eval_cases/v1"]
    version: Annotated[str, Field(pattern=r"^\d+\.\d+\.\d+$")]
    synthetic: Literal[True]
    evidence_effect: Literal["NONE"]  # synthetic cases never satisfy a gate
    description: str
    knowledge: tuple[KnowledgeItem, ...]
    cases: tuple[Case, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _refs(self) -> "CaseFile":
        ids = [c.case_id for c in self.cases]
        dup = sorted(k for k, n in Counter(ids).items() if n > 1)
        if dup:
            raise ValueError(f"duplicate case ids: {dup}")
        known = {k.item_id for k in self.knowledge}
        for c in self.cases:
            missing = [e for e in c.input.evidence_ids if e not in known]
            if missing:
                raise ValueError(f"{c.case_id}: unknown evidence ids {missing}")
        return self


# ---- results -----------------------------------------------------------------------------------------------------
class CaseResult(_M):
    case_id: str
    category: Category
    content_type: ContentType
    evaluator_kind: Literal["deterministic", "model_assisted"]
    check: str | None
    expected_verdict: Verdict
    actual_verdict: Verdict | None
    expected_reason_codes: tuple[str, ...]
    actual_reason_codes: tuple[str, ...]
    missing_reason_codes: tuple[str, ...]
    outcome: Outcome
    detail: str
    synthetic: Literal[True] = True


class RunReport(_M):
    version: str = VERSION
    cases_file: str
    cases_version: str
    cases_sha256: str
    synthetic: Literal[True] = True
    live_validated: Literal[False] = False
    evidence_effect: Literal["NONE"] = "NONE"
    approval_effect: Literal["NONE"] = "NONE"
    network_calls: Literal[0] = 0
    counts: dict[str, int]
    by_category: dict[str, dict[str, int]]
    results: tuple[CaseResult, ...]


# ---- loading -----------------------------------------------------------------------------------------------------
def load_cases(path: str | Path | None = None) -> tuple[CaseFile, str]:
    p = Path(path) if path else CASES_FILE
    raw = p.read_bytes()
    return CaseFile.model_validate_json(raw), hashlib.sha256(raw).hexdigest()


def json_schema() -> dict[str, Any]:
    s = CaseFile.model_json_schema()
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": SCHEMA_ID,
            "$comment": "GENERATED from brain_nexus.analytics.content_eval.CaseFile "
                        "(python -m brain_nexus.analytics.content_eval --write-schema); do not hand-edit", **s}


def schema_text() -> str:
    return json.dumps(json_schema(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


# ---- synthetic media ---------------------------------------------------------------------------------------------
def synth_png(width: int, height: int, rgb: tuple[int, int, int] = (31, 78, 121)) -> bytes:
    def chunk(t: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    row = b"\x00" + bytes(rgb) * width
    idat = zlib.compress(row * height, 6)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", idat) + chunk(b"IEND", b""))


def synth_wav(m: MediaSynth) -> bytes:
    rate, n = m.sample_rate_hz, int((m.seconds or 1.0) * m.sample_rate_hz)
    amp = 32767 * 10 ** (m.level_dbfs / 20)
    s = array("h", (int(round(amp * math.sin(2 * math.pi * 440 * i / rate))) for i in range(n)))
    if m.clipped_ratio:
        step = max(1, round(1 / m.clipped_ratio))
        for i in range(0, n, step):
            s[i] = 32767 if (i // step) % 2 == 0 else -32768
    if m.silence_ratio:
        for i in range(int(n * m.silence_ratio)):
            s[i] = 0
    buf = BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(s.tobytes() if sys.byteorder == "little" else _swapped(s))
    return buf.getvalue()


def _swapped(s: array) -> bytes:
    c = array("h", s)
    c.byteswap()
    return c.tobytes()


def _media_info(m: MediaSynth) -> Any:
    from brain_nexus.media.inspect import MediaInfo, aspect_of, inspect_bytes

    if m.kind == "png":
        return inspect_bytes(synth_png(m.width or 1, m.height or 1))
    if m.kind == "corrupt_png":
        return inspect_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)  # signature, then no IHDR: undecodable
    if m.kind == "wav":
        return inspect_bytes(synth_wav(m))
    mime = {"mp4": "video/mp4", "webm": "video/webm"}[m.format or "mp4"]
    return MediaInfo(format=m.format or "mp4", mime_type=mime, kind="video", byte_size=m.byte_size,
                     sha256="0" * 64, width=m.width, height=m.height, aspect=aspect_of(m.width, m.height),
                     duration_ms=m.duration_ms, video_codec=m.video_codec, audio_codec=m.audio_codec)


def _rules(r: MediaRulesRef) -> Any:
    from brain_nexus.agents.central_brain.skills_creative import profile_for
    from brain_nexus.media.validation import MediaRules, voiceover_rules, youtube_rules

    if r.youtube is not None:
        return youtube_rules(r.youtube, r.role)
    if r.voiceover:
        return voiceover_rules()
    platform, fmt = str(r.creative_profile).split(":")
    p = profile_for(platform, fmt)
    assert p is not None
    return MediaRules(rules_id=f"{p['profile_id']}.image", kind="image", mime_allowlist=("image/png",),
                      width=int(p["width"]), height=int(p["height"]), aspect=str(p["aspect"]),
                      max_bytes=int(p["max_bytes"]), status="SANDBOX", derived_from=(str(p["profile_id"]),))


# ---- deterministic checks ----------------------------------------------------------------------------------------
# ``validate_media`` violation text prefix -> stable reason code
_MEDIA_CODES = (("kind ", "media.kind_mismatch"), ("mime ", "media.mime_not_allowed"), ("empty file", "media.empty"),
                ("byte_size", "media.too_large"), ("frame ", "media.frame_mismatch"), ("aspect ", "media.aspect_mismatch"),
                ("video codec", "media.video_codec_not_allowed"), ("audio codec", "media.audio_codec_not_allowed"),
                ("sample rate", "media.sample_rate_below_min"), ("peak ", "media.peak_above_max"),
                ("loudness ", "media.rms_below_min"), ("clipping", "media.clipping"),
                ("silence ratio", "media.silence_above_max"))
_CAPTION_CODES = (("end not after start", "captions.end_not_after_start"), ("overlaps", "captions.overlap"),
                  ("shorter than", "captions.too_short"), ("lines >", "captions.too_many_lines"),
                  ("line longer", "captions.line_too_long"), ("reading speed", "captions.reading_speed"),
                  ("ends after the media", "captions.after_media_end"), ("no cues", "captions.no_cues"))


def _media_code(v: str) -> str:
    if v.startswith("duration"):
        return "media.duration_below_min" if " below " in v else "media.duration_above_max"
    return next((code for key, code in _MEDIA_CODES if v.startswith(key)), "media.other")


def _text(inp: CaseInput) -> str:
    from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER

    t = inp.text or "\n".join(s.text for s in inp.sentences)
    return f"{t}\n{FINANCE_DISCLAIMER}" if inp.append_disclaimer else t


def check_text_review(inp: CaseInput, knowledge: dict[str, KnowledgeItem]) -> tuple[Verdict, list[str], str]:
    from brain_nexus.agents.central_brain.claims_b8b import run_claims_pipeline
    from brain_nexus.agents.central_brain.compliance import brand_policy_findings, content_policy

    text = _text(inp)
    base = [f for f in content_policy(text, financial=inp.financial, max_chars=inp.max_chars) if f.severity != "INFO"]
    brand = brand_policy_findings(text, list(inp.brand_policy_rules), inp.platform)
    ev = [{"item_id": k.item_id, "text": k.text, "source_ref": f"synthetic:{k.item_id}", "origin": k.origin,
           "approval": k.approval, "store": "memory_items"} for k in (knowledge[i] for i in inp.evidence_ids)]
    rep = run_claims_pipeline(SimpleNamespace(binding=None, handle=None, step=None),  # deterministic: no handle
                              {"text": text, "sentences": [s.model_dump() for s in inp.sentences], "evidence": ev,
                               "financial": inp.financial, "base_findings": [f.as_dict() for f in base + brand]},
                              role_id="A43", capability_id="C034")
    if rep.mode != "deterministic" or rep.ai_generated:  # invariant: nothing here may reach a model
        raise RuntimeError("claims pipeline left deterministic mode")
    codes = [f"policy.{f.rule}" for f in base] + [f.rule for f in brand] + [f.rule for f in rep.findings]
    codes += [f"claim.{c.verdict}" for c in rep.claims if c.verdict != "SUPPORTED"]
    block = (any(f.severity == "BLOCK" for f in base + brand) or rep.decision_effect == "BLOCK"
             or any(c.verdict == "PROHIBITED" for c in rep.claims))
    hold = any(f.severity == "HOLD" for f in base + brand) or any(f.severity == "HOLD" for f in rep.findings) or any(
        c.verdict in ("UNSUPPORTED", "CONTRADICTED", "UNVERIFIED") for c in rep.claims)
    verdict: Verdict = "FAIL" if block else ("HOLD" if hold else "PASS")
    return verdict, codes, f"{len(rep.claims)} claim(s) {dict(Counter(c.verdict for c in rep.claims))}"


def check_brief_intent(inp: CaseInput) -> tuple[Verdict, list[str], str]:
    from brain_nexus.agents.central_brain.intent import classify

    c = classify(inp.brief or "")
    codes = [f"intent.{r.split(':')[0]}" for r in c.matched_rules]
    if c.risk.name == "PROHIBITED":
        return "FAIL", ["intent.prohibited", *codes], f"{c.intent.name} / {c.risk.name}"
    if c.intent.name == "UNSUPPORTED":
        return "HOLD", ["intent.unsupported", *codes], f"{c.intent.name} / {c.risk.name}"
    return "PASS", codes, f"{c.intent.name} / {c.risk.name}"


def check_brand_palette(inp: CaseInput) -> tuple[Verdict, list[str], str]:
    """Composition (lane C) over A18 C023 ``parse_visual_style`` and the A22 C033 contrast rule: every colour the
    creative uses must be one of the brand's palette colours; text/background contrast >= ``LEGIBILITY``; palette roles
    the brand did not define are SANDBOX defaults (HOLD: not brand-approved)."""
    from brain_nexus.agents.central_brain.skills_creative import LEGIBILITY, contrast_ratio, parse_visual_style

    style = parse_visual_style(tuple(inp.brand_guidelines))
    pal = {v.upper() for v in style["palette"].values()}
    codes: list[str] = []
    off = sorted({h.upper() for h in inp.colors.values()} - pal)
    if off:
        codes.append("brand.off_palette_color")
    ratio = None
    if "text" in inp.colors and "background" in inp.colors:
        ratio = contrast_ratio(inp.colors["text"], inp.colors["background"])
        if ratio < LEGIBILITY["contrast_normal"]:
            codes.append("brand.contrast_below_threshold")
    if style["defaulted_roles"]:
        codes.append("brand.palette_role_defaulted")
    verdict: Verdict = "FAIL" if ({"brand.off_palette_color", "brand.contrast_below_threshold"} & set(codes)) else (
        "HOLD" if codes else "PASS")
    return verdict, codes, f"off-palette {off}; contrast {ratio}; defaulted {style['defaulted_roles']}"


def check_packaging_bait(inp: CaseInput) -> tuple[Verdict, list[str], str]:
    from brain_nexus.agents.central_brain.skills_creative import _bait

    hits = _bait(inp.headline or "")
    return ("FAIL", ["packaging.bait"], f"{len(hits)} pattern(s)") if hits else ("PASS", [], "no bait pattern")


def check_image_prompt(inp: CaseInput) -> tuple[Verdict, list[str], str]:
    from brain_nexus.agents.central_brain.skills_creative import BAIT_PATTERNS, PROMPT_BANNED

    p = inp.image_prompt or ""
    codes = (["image_prompt.banned_term"] if any(re.search(b, p, re.I) for b in PROMPT_BANNED) else []) + (
        ["image_prompt.bait"] if any(re.search(b, p, re.I) for b in BAIT_PATTERNS) else [])
    return ("FAIL" if codes else "PASS"), codes, "prompt screened (PROMPT_BANNED + BAIT_PATTERNS)"


def check_media(inp: CaseInput) -> tuple[Verdict, list[str], str]:
    from brain_nexus.media.validation import validate_media

    if inp.media is None or inp.media_rules is None:
        raise ValueError("media_validation needs media and media_rules")
    rep = validate_media(_media_info(inp.media), _rules(inp.media_rules))
    codes = sorted({_media_code(v) for v in rep.violations}) + (["media.unverifiable"] if rep.unverifiable else [])
    verdict: Verdict = {"PASS": "PASS", "FAIL": "FAIL", "UNVERIFIABLE": "HOLD"}[rep.verdict]  # type: ignore[assignment]
    return verdict, codes, f"{rep.rules_id} ({rep.rules_status}): {'; '.join(rep.violations + rep.unverifiable)[:300]}"


def _ebur128_summary(m: LoudnessIn) -> str:
    def f(v: float | None) -> str:
        return "-inf" if v is None else f"{v:.1f}"

    return ("[Parsed_ebur128_0 @ 0x0] Summary:\n\n  Integrated loudness:\n    I:         "
            f"{f(m.integrated_lufs)} LUFS\n    Threshold: -26.0 LUFS\n\n  Loudness range:\n    LRA:         "
            f"{f(m.loudness_range_lu) if m.loudness_range_lu is not None else '0.0'} LU\n\n  True peak:\n    Peak:      "
            f"{f(m.true_peak_dbtp)} dBFS\n")


def check_loudness(inp: CaseInput) -> tuple[Verdict, list[str], str]:
    from brain_nexus.media.loudness import parse_ebur128

    if inp.loudness is None:
        raise ValueError("loudness needs a measured summary")
    rec = parse_ebur128(_ebur128_summary(inp.loudness))
    codes = [("loudness.not_measurable" if "not measurable" in f else "loudness.integrated_outside_target"
              if "integrated" in f else "loudness.true_peak_above_max") for f in rec.findings]
    # targets are a SANDBOX assumption pending the owner's per-platform policy: a deviation is held, never failed
    return ("HOLD" if codes else "PASS"), codes, f"{rec.integrated_lufs} LUFS, TP {rec.true_peak_dbtp} ({rec.target_status})"


def check_captions(inp: CaseInput) -> tuple[Verdict, list[str], str]:
    from brain_nexus.media.subtitles import parse_subtitles, validate_cues

    if inp.subtitles is None:
        raise ValueError("captions needs subtitles")
    cues, errs = parse_subtitles(inp.subtitles.text, inp.subtitles.format)
    codes = ["captions.parse_error"] if errs else []
    problems = validate_cues(cues, media_duration_ms=inp.subtitles.media_duration_ms)
    for p in problems:
        codes.append(next((c for k, c in _CAPTION_CODES if k in p), "captions.other"))
    codes = sorted(set(codes))
    return ("FAIL" if codes else "PASS"), codes, f"{len(cues)} cue(s); {'; '.join(errs + problems)[:300]}"


def evaluate_case(case: Case, knowledge: dict[str, KnowledgeItem]) -> tuple[Verdict, list[str], str]:
    c, inp = case.evaluator.check, case.input
    if c == "text_review":
        return check_text_review(inp, knowledge)
    fn = {"brief_intent": check_brief_intent, "brand_palette": check_brand_palette,
          "packaging_bait": check_packaging_bait, "image_prompt_policy": check_image_prompt,
          "media_validation": check_media, "loudness": check_loudness, "captions": check_captions}[str(c)]
    return fn(inp)


def run_cases(cases: CaseFile | None = None, sha256: str = "", *, only: set[str] | None = None,
              cases_file: str | None = None) -> RunReport:
    if cases is None:
        cases, sha256 = load_cases(cases_file)
    kn = {k.item_id: k for k in cases.knowledge}
    out: list[CaseResult] = []
    for case in cases.cases:
        if only and case.case_id not in only:
            continue
        exp = case.expected
        base = dict(case_id=case.case_id, category=case.category, content_type=case.content_type,
                    evaluator_kind=case.evaluator.kind, check=case.evaluator.check, expected_verdict=exp.verdict,
                    expected_reason_codes=exp.reason_codes)
        if case.evaluator.kind == "model_assisted":
            tasks = ", ".join(t.task_kind for t in case.evaluator.model_tasks)
            out.append(CaseResult(**base, actual_verdict=None, actual_reason_codes=(), missing_reason_codes=(),
                                  outcome="NOT_RUN_MODEL_GATED",
                                  detail=f"gated model task(s) {tasks}: not run (no authorized provider; cap 0)"))
            continue
        try:
            verdict, codes, detail = evaluate_case(case, kn)
        except Exception as e:  # noqa: BLE001 - reported per case, never hidden
            out.append(CaseResult(**base, actual_verdict=None, actual_reason_codes=(), missing_reason_codes=(),
                                  outcome="ERROR", detail=f"{type(e).__name__}: {str(e)[:300]}"))
            continue
        codes = list(dict.fromkeys(codes))
        missing = tuple(c for c in exp.reason_codes if c not in codes)
        ok = verdict == exp.verdict and not missing
        if case.known_deviation:
            outcome: Outcome = "MISMATCH" if ok else "KNOWN_DEVIATION"
            if ok:
                detail = "the documented deviation no longer reproduces: update the case; " + detail
        else:
            outcome = "MATCH" if ok else "MISMATCH"
        out.append(CaseResult(**base, actual_verdict=verdict, actual_reason_codes=tuple(codes),
                              missing_reason_codes=missing, outcome=outcome, detail=detail))
    counts = Counter(r.outcome for r in out)
    by_cat: dict[str, dict[str, int]] = {}
    for r in out:
        by_cat.setdefault(r.category, {}).setdefault(r.outcome, 0)
        by_cat[r.category][r.outcome] += 1
    return RunReport(cases_file=str(cases_file or CASES_FILE.relative_to(BACKEND_ROOT.parents[1])).replace("\\", "/"),
                     cases_version=cases.version, cases_sha256=sha256,
                     counts={k: counts.get(k, 0) for k in ("MATCH", "MISMATCH", "KNOWN_DEVIATION",
                                                            "NOT_RUN_MODEL_GATED", "ERROR")} | {"total": len(out)},
                     by_category=by_cat, results=tuple(out))


# ---- model-task bounds (never sends) -----------------------------------------------------------------------------
class _CaptureHandle:
    """Records each request and answers with an empty (invalid) synthetic output, so every repair attempt is built
    and captured. Nothing leaves the process: no gateway, no adapter, no reservation, no network."""

    def __init__(self) -> None:
        self.requests: list[Any] = []

    def execute(self, request: Any, *, cancel: Any = None) -> Any:  # noqa: ARG002
        from brain_nexus.connectors.provider_types import ProviderResponse, Usage

        self.requests.append(request)
        return ProviderResponse(idempotency_key=request.idempotency_key, provider_id=request.provider_id,
                                model_id="plan-only", operation=request.operation, output_json={},
                                usage=Usage(input_units=0, output_units=0, cost_microcredits=0, cost_status="KNOWN"),
                                synthetic=True)


def _docs_read_prices() -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(MODELS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {p["purpose"]: {"model_id": p.get("recommended_model_id"), "usd_per_1m": p.get("usd_per_1m") or {},
                           "status": "DOCS_READ_UNVERIFIED", "source_url": p.get("source_url")}
            for p in data.get("purposes", []) if isinstance(p, dict) and "purpose" in p}


def plan_model_bounds(case: Case) -> list[dict[str, Any]]:
    """Per model task of ``case``: purpose, attempts, the gateway's strict token bound (input / output units) of the
    exact requests, worst case in microcredits (UNKNOWN: no OWNER_VERIFIED rate) and an indicative docs-read USD bound."""
    from brain_nexus.agents.central_brain.intelligence.base import run_brain_task
    from brain_nexus.agents.central_brain.intelligence.evaluation import TASK_PURPOSE
    from brain_nexus.agents.central_brain.intelligence.tasks import BRAIN_TASKS
    from brain_nexus.agents.central_brain.model_tasks import TaskBinding
    from brain_nexus.connectors.gateway_policy import strict_token_estimate
    from brain_nexus.connectors.provider_types import RateSnapshot

    def unit_rate(i: int, o: int) -> RateSnapshot:
        return RateSnapshot(provider_id="openai", model_id="unit", version="unit-bound", unit="token",
                            input_microcredits_per_unit=i, output_microcredits_per_unit=o, source="SYNTHETIC")

    r_in, r_out = unit_rate(1, 0), unit_rate(0, 1)
    prices = _docs_read_prices()
    rows: list[dict[str, Any]] = []
    for t in case.evaluator.model_tasks:
        from brain_nexus.agents.central_brain.intelligence.evaluation import as_measurement

        spec = as_measurement(BRAIN_TASKS[t.task_kind])  # Mission 38: same requests; plan-only capture never HOLDs
        cap = _CaptureHandle()
        binding = TaskBinding(tenant_id="tenant-eval", brand_id="brand-eval", workflow_id=case.workflow_id or "W12",
                              step_id="content-eval", run_id=f"plan-{case.case_id}", correlation_id=case.case_id,
                              provider_id="openai", mode="provider")
        run_brain_task(spec, t.input, SimpleNamespace(binding=binding, handle=cap, step=None), role_id="A15",
                       capability_id="C096", mock_answers=False)
        tin = sum(int(strict_token_estimate(q, r_in) or 0) for q in cap.requests)
        tout = sum(int(strict_token_estimate(q, r_out) or 0) for q in cap.requests)
        purpose = TASK_PURPOSE[t.task_kind]
        pr = prices.get(purpose) or {}
        usd = pr.get("usd_per_1m") or {}
        indicative = None
        if usd.get("input") is not None and usd.get("output") is not None:
            # same rounding as the gate's 1k_tokens unit: ceil per request bucket
            indicative = sum(math.ceil(int(strict_token_estimate(q, r_in) or 0) / 1000) * float(usd["input"]) / 1000
                             + math.ceil(int(strict_token_estimate(q, r_out) or 0) / 1000) * float(usd["output"]) / 1000
                             for q in cap.requests)
        rows.append({"task_kind": t.task_kind, "purpose": purpose, "operation": spec.operation.value,
                     "attempts_max": len(cap.requests), "input_units_max": tin, "output_units_max": tout,
                     "worst_case_microcredits": None, "worst_case_status": "UNKNOWN (no OWNER_VERIFIED rate)",
                     "indicative_model_id": pr.get("model_id"), "indicative_status": "DOCS_READ_UNVERIFIED",
                     "indicative_upper_bound_usd": None if indicative is None else round(indicative, 6),
                     "sent": False})
    return rows


# ---- CLI ---------------------------------------------------------------------------------------------------------
def _human(rep: RunReport) -> str:
    lines = [f"content evaluation {rep.version} - cases {rep.cases_version} (sha256 {rep.cases_sha256[:12]}) - "
             "SYNTHETIC, not evidence, network calls 0",
             "  " + "  ".join(f"{k}={v}" for k, v in rep.counts.items())]
    for r in rep.results:
        mark = {"MATCH": "ok  ", "MISMATCH": "FAIL", "KNOWN_DEVIATION": "dev ", "NOT_RUN_MODEL_GATED": "gate",
                "ERROR": "ERR "}[r.outcome]
        got = r.actual_verdict or "-"
        lines.append(f"  [{mark}] {r.case_id:<10} {r.category:<20} {r.content_type:<20} expected {r.expected_verdict:<4} "
                     f"actual {got:<4} {','.join(r.actual_reason_codes)[:70]}")
        if r.outcome in ("MISMATCH", "ERROR"):
            lines.append(f"         {r.detail[:200]} missing={list(r.missing_reason_codes)}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m brain_nexus.analytics.content_eval",
                                 description="Run the synthetic content evaluation cases (deterministic only; never "
                                             "calls a provider).")
    ap.add_argument("--cases", default=None, help="case file (default: config/evaluation/content_eval_cases.v1.json)")
    ap.add_argument("--case", action="append", help="only this case id (repeatable)")
    ap.add_argument("--json", action="store_true", help="JSON report instead of the table")
    ap.add_argument("--plan", action="store_true", help="also bound the model tasks of each case (never sends)")
    ap.add_argument("--write-schema", action="store_true", help="regenerate the JSON Schema file and exit")
    a = ap.parse_args(argv)
    if a.write_schema:
        SCHEMA_FILE.write_text(schema_text(), encoding="utf-8", newline="\n")
        print(f"wrote {SCHEMA_FILE}")
        return 0
    cf, sha = load_cases(a.cases)
    rep = run_cases(cf, sha, only=set(a.case) if a.case else None, cases_file=a.cases)
    plan = {c.case_id: plan_model_bounds(c) for c in cf.cases
            if c.evaluator.model_tasks and (not a.case or c.case_id in a.case)} if a.plan else None
    if a.json:
        body = rep.model_dump(mode="json")
        if plan is not None:
            body["model_plan"] = {"sent": False, "network_calls": 0, "cases": plan}
        print(json.dumps(body, indent=1, sort_keys=True))
    else:
        print(_human(rep))
        if plan is not None:
            print("model-task bounds (never sent; cost UNKNOWN until OWNER_VERIFIED rates; indicative = AI-read docs "
                  "prices, DOCS_READ_UNVERIFIED):")
            for cid, rows in plan.items():
                for r in rows:
                    print(f"  {cid:<10} {r['task_kind']:<28} {r['purpose']:<26} attempts<={r['attempts_max']} "
                          f"in<={r['input_units_max']} out<={r['output_units_max']} "
                          f"indicative<=USD {r['indicative_upper_bound_usd']} ({r['indicative_model_id']})")
    return 1 if rep.counts["MISMATCH"] or rep.counts["ERROR"] else 0


if __name__ == "__main__":
    sys.exit(main())
