"""The typed, versioned real-provider benchmark definition (Mission 41 Lane E, operator-approved beyond RC4).

Twelve Forex / financial-education deliverables: three static graphics in different layout families, one financial
infographic, one multi-slide carousel, two YouTube thumbnails, one motion graphic, one faceless Short, one presenter
Short, one hybrid presenter + B-roll Short and one long-form educational sample. Each deliverable records its format,
the product workflow / variant that produces it, platform and aspect, duration and character bounds, the provider
ROLE of every step (the provider itself is resolved from the provider-pipeline configuration per brand and mode, never
hard-coded here), the research inputs (the brand's approved knowledge the copy is derived from, plus the intelligence
hub rows the brief builder finds), the creative-brief inputs and the stages it belongs to.

Copy rules: every statement is derived from the approved brand-knowledge items named in ``knowledge_refs``
(``agents.central_brain.seed_knowledge`` + ``scenarios.inprocess.FULLER`` in the sandbox; a client's own approved
knowledge in production); no number appears unless a verified calculation produced it (D04); no market data, price,
prediction, signal or return; the finance disclaimer is added by the brief builder. The brief builder still runs the
deterministic compliance rules and the claim ledger on this copy (a failure refuses the brief).

Stages: ``smoke`` = D01 (the artwork graphic) + D10 (the presenter Short); ``full`` = all twelve deliverables. A mock run
uses the four synthetic samples (L1..L4) and these prepared words. A real run uses neither: it makes ``pieces``
(``media/benchmark/pieces``) through the product's own production runs, with scripts written from approved facts. ``first`` is the old name of ``smoke`` and is still accepted.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from functools import lru_cache
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.media.benchmark import LABEL
from brain_nexus.media.benchmark.pieces import PIECES

SCHEMA_ID = "bn.benchmark.m41.v1"
# 2026-12-24.2: the D02 myth no longer uses an absolute word ("always"): the deterministic claim ledger types any
# sentence with one as PREDICTIVE -> PROHIBITED, so the brief was refused whenever the seed put the myth on screen.
VERSION = "2026-12-25.2"
NICHE = {"industry": "Financial services", "category": "Financial education", "subcategory": "Forex education",
         "niche": "Forex risk management for beginners"}
Stage = Literal["smoke", "full"]
STAGES: tuple[Stage, ...] = ("smoke", "full")
Role = Literal["copy", "text", "narration", "presenter", "local", "store", "qc"]
StepName = Literal["copy", "artwork", "narration", "presenter", "composition", "qc", "store"]
Pipeline = Literal["whatsapp", "shorts", "longform", "static", "carousel"]
WORKFLOW = {"whatsapp": "W06", "shorts": "W09", "longform": "W08", "static": "W10", "carousel": "W10"}
PRESENTER_SCRIPT_MAX_CHARS = 456   # duration_bound_s(456 chars) = ceil(456 / 8) + 3 = 60 s: ONE 60 s billing increment
NARRATION_SAMPLE_MAX_CHARS = 600   # 600 chars x USD 0.08 / 1K = USD 0.048 <= the proposed USD 0.05 per-request limit
DISCLAIMER = "Educational content only. Not financial advice. Trading involves risk of loss."

# The approved brand-knowledge items the copy is derived from (titles, as stored by the sandbox seed).
KNOWLEDGE = {
    "risk_per_trade": "Risk per trade", "stop_loss": "Stop-loss orders", "position_size": "Position size",
    "leverage": "Leverage", "trading_plan": "Trading plan", "risk_practice": "Risk management in practice",
    "stop_placement": "Placing a stop-loss", "leverage_practice": "Leverage in practice",
    "sizing_each": "Sizing each position",
}


class _M(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class BenchmarkStep(_M):
    step: StepName
    role: Role                      # which provider-pipeline role decides the provider of this step
    note: str = ""


class BenchmarkBriefInput(_M):
    """Exactly the creative-lab brief item (``/sandbox/v1/creative/lab/briefs``) for this deliverable."""
    topic: str = Field(min_length=3, max_length=120)
    topic_key: str | None = None
    format_key: str
    platform: Literal["youtube", "whatsapp"]
    aspect: Literal["1:1", "4:5", "9:16", "16:9"]
    units: int | None = None
    calc_kind: str | None = None
    calc_inputs: dict[str, float] | None = None
    copy_override: dict[str, Any] | None = None
    artwork_led: bool | None = None  # the picture is shown large (the deliverable of the paid image sample)

    def item(self) -> dict[str, Any]:
        return {k: v for k, v in self.model_dump(mode="json").items() if v is not None}


class BenchmarkDeliverable(_M):
    deliverable_id: str = Field(pattern=r"^D(0[1-9]|1[0-2])$")
    title: str
    category: Literal["static_graphic", "financial_infographic", "carousel", "youtube_thumbnail", "motion_graphic",
                      "faceless_short", "presenter_short", "hybrid_short", "longform"]
    format_key: str
    variant: str                      # the product variant (creative-lab format + layout-family rule)
    production_pipeline: Pipeline     # the Central Brain production run that gives the content identity
    workflow_id: str
    platform: Literal["youtube", "whatsapp"]
    aspect: str
    kind: Literal["static", "carousel", "thumbnail", "video"]
    min_duration_ms: int | None = None
    max_duration_ms: int | None = None
    narration_max_chars: int | None = None
    presenter_max_chars: int | None = None
    steps: tuple[BenchmarkStep, ...]
    production_topic: str             # supported by the brand's approved knowledge (stage 5 holds otherwise)
    knowledge_refs: tuple[str, ...]
    brief: BenchmarkBriefInput
    content_of: str | None = None     # a thumbnail shares the content identity of the video it belongs to
    stages: tuple[Stage, ...]
    compliance: dict[str, Any]


class BenchmarkSample(_M):
    """A sample of a mock run of the ``smoke`` stage (one mock request each, except the local composition)."""
    sample_id: Literal["L1", "L2", "L3", "L4"]
    deliverable_id: str
    op: Literal["artwork_image", "narration", "presenter", "composed_video"]
    role: Role
    text: str = ""
    max_chars: int | None = None
    width: int | None = None
    height: int | None = None
    aspect: str | None = None
    section_index: int | None = None
    # the provider this step is defined for in a real run; the brand's provider selection must resolve to it
    live_provider: Literal["openai", "elevenlabs", "heygen"] | None = None
    note: str = ""


class BenchmarkStage(_M):
    stage: Stage
    deliverables: tuple[str, ...]
    samples: tuple[str, ...]
    live: Literal["DEFINED", "NOT_DEFINED"]
    note: str


class BenchmarkMost(_M):
    """The fixed maximum per kind of order of one real piece (``media.piece_limits``); a larger order is refused."""
    pictures: int
    speeches: int
    speech_characters: int
    clips: int
    clip_seconds: int
    longest_clip: int
    scenes: int
    scene_seconds: int
    motion: int
    motion_seconds: int


class BenchmarkPiece(_M):
    """A piece of a real run: a topic for the product, never a prepared text (``pieces``)."""
    piece_id: str
    title: str
    category: str
    format: str
    platform: str
    aspect: str
    topic: str
    knowledge: tuple[str, ...]
    stage: Stage
    language: Literal["en", "hi"] | None = None
    most: BenchmarkMost


class BenchmarkDefinition(_M):
    schema_id: Literal["bn.benchmark.m41.v1"] = SCHEMA_ID
    version: str = VERSION
    label: str = LABEL
    niche: dict[str, str]
    deliverables: tuple[BenchmarkDeliverable, ...]
    samples: tuple[BenchmarkSample, ...]
    stages: tuple[BenchmarkStage, ...]
    pieces: tuple[BenchmarkPiece, ...]
    composed_script: dict[str, Any]
    rules: tuple[str, ...]
    definition_sha256: str = ""

    def deliverable(self, did: str) -> BenchmarkDeliverable:
        for d in self.deliverables:
            if d.deliverable_id == did:
                return d
        raise KeyError(did)

    def stage(self, name: str) -> BenchmarkStage:
        for s in self.stages:
            if s.stage == name:
                return s
        raise KeyError(name)

    def sample(self, sid: str) -> BenchmarkSample:
        for s in self.samples:
            if s.sample_id == sid:
                return s
        raise KeyError(sid)


def _copy(ref: str, headline: str, key_message: str, points: list[str], takeaway: str, *, highlight: str = "",
          hook: str = "", myth: str = "", fact: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {"script_ref": f"bm41-{ref}", "headline": headline, "key_message": key_message,
                           "points": points, "takeaway": takeaway}
    for k, v in (("highlight", highlight), ("hook", hook), ("myth", myth), ("fact", fact)):
        if v:
            out[k] = v
    return out


_STATIC = (BenchmarkStep(step="copy", role="copy", note="derived from approved brand knowledge (no provider call)"),
           BenchmarkStep(step="artwork", role="text", note="one artwork image through the provider gateway"),
           BenchmarkStep(step="composition", role="local",
                         note="creative-lab layered composition (Playwright/Chromium)"),
           BenchmarkStep(step="qc", role="qc", note="deterministic QC rubric (+ mock AI advisory, weight 0)"),
           BenchmarkStep(step="store", role="store",
                         note="configured media store (Cloudinary when selected + authorized)"))


def _video(*, narration: bool, presenter: bool, artwork: bool = True) -> tuple[BenchmarkStep, ...]:
    s = [BenchmarkStep(step="copy", role="copy", note="derived from approved brand knowledge (no provider call)")]
    if artwork:
        s.append(BenchmarkStep(step="artwork", role="text", note="one artwork image through the provider gateway"))
    if narration:
        s.append(BenchmarkStep(step="narration", role="narration", note="narration through the provider gateway"))
    if presenter:
        s.append(BenchmarkStep(step="presenter", role="presenter", note="presenter clip through the provider gateway "
                                                               "(presenter_audio route from the pipeline)"))
    s += [BenchmarkStep(step="composition", role="local", note="creative-lab scene composition + FFmpeg encode"),
          BenchmarkStep(step="qc", role="qc", note="deterministic QC rubric (+ mock AI advisory, weight 0)"),
          BenchmarkStep(step="store", role="store",
                        note="configured media store (Cloudinary when selected + authorized)")]
    return tuple(s)


def _bounds(format_key: str, platform: str) -> tuple[int | None, int | None]:
    from brain_nexus.media.creative.formats import resolve

    _fmt, spec = resolve(format_key, platform)
    return getattr(spec, "min_duration_ms", None), getattr(spec, "max_duration_ms", None)


def _deliverables() -> tuple[BenchmarkDeliverable, ...]:
    rm, ps = "Risk management basics for forex beginners", "Position sizing basics for forex beginners"
    fin = {"financial": True, "disclaimer": "added by the brief builder (compliance.FINANCE_DISCLAIMER)",
           "claims": "claim ledger + deterministic compliance rules at brief time; PROHIBITED refuses the brief",
           "numbers": "none (no verified calculation in this item)"}
    rows: list[dict[str, Any]] = [
        dict(deliverable_id="D01", title="Static graphic: loss limit per trade", category="static_graphic",
             format_key="social_static", production_pipeline="static", platform="whatsapp", aspect="1:1",
             kind="static", production_topic=rm, knowledge_refs=("risk_per_trade", "risk_practice", "position_size"),
             stages=("smoke", "full"), brief=BenchmarkBriefInput(
                 topic="Forex loss limits per trade", format_key="social_static", platform="whatsapp", aspect="1:1",
                 artwork_led=True, copy_override=_copy("d01", "Decide your loss limit before you trade",
                                     "Risk management means deciding in advance how much of your trading capital you "
                                     "are prepared to lose on a single trade.",
                                     ["Write the limit down before you open a position.",
                                      "Use a stop-loss order to act on that limit.",
                                      "Size the position from the distance to the stop-loss."],
                                     "Set the limit first, then plan the trade.", highlight="before you trade",
                                     hook="How much could this one trade cost you?"))),
        dict(deliverable_id="D02", title="Static graphic: what a stop-loss order does", category="static_graphic",
             format_key="educational_graphic", production_pipeline="static", platform="whatsapp", aspect="4:5",
             kind="static", production_topic="Stop-loss basics for forex beginners",
             knowledge_refs=("stop_loss", "stop_placement"), stages=("full",), brief=BenchmarkBriefInput(
                 topic="Forex stop-loss orders explained", format_key="educational_graphic", platform="whatsapp",
                 aspect="4:5",
                 copy_override=_copy("d02", "What a stop-loss order does",
                                     "A stop-loss order closes a position at a pre-set level to limit a loss.",
                                     ["It closes the position at a level you set in advance.",
                                      "Fast markets can fill it at a worse price.",
                                      "Place it where your trade idea is proven wrong.",
                                      "Do not pick a distance only to feel comfortable."],
                                     "A stop-loss limits a loss, but the fill price can differ.",
                                     highlight="stop-loss", myth="A stop-loss fills at exactly the level you set.",
                                     fact="Fast markets can fill a stop-loss at a worse price than the level set."))),
        dict(deliverable_id="D03", title="Static graphic: leverage works both ways", category="static_graphic",
             format_key="market_education", production_pipeline="static", platform="whatsapp", aspect="1:1",
             kind="static", production_topic="Leverage basics for forex beginners",
             knowledge_refs=("leverage", "leverage_practice", "risk_per_trade"), stages=("full",),
             brief=BenchmarkBriefInput(
                 topic="Forex leverage, both ways", format_key="market_education", platform="whatsapp", aspect="1:1",
                 copy_override=_copy("d03", "Leverage works in both directions",
                                     "Leverage increases both potential gains and potential losses, so a small price "
                                     "move can cause a large loss relative to the money in your account.",
                                     ["It magnifies losses as much as gains.",
                                      "A small move against you can remove a large share of the account.",
                                      "Decide the loss limit before choosing a position size."],
                                     "Treat leverage as a risk setting first.", highlight="both directions",
                                     myth="Leverage only makes winning trades bigger.",
                                     fact="Leverage increases both potential gains and potential losses."))),
        dict(deliverable_id="D04", title="Financial infographic: an emergency fund before trading",
             category="financial_infographic", format_key="financial_infographic", production_pipeline="static",
             platform="whatsapp", aspect="4:5", kind="static",
             # its own topic: an active topic is unique per calendar channel, and D01 holds rm on the static channel
             production_topic="Risk management in practice for forex beginners",
             knowledge_refs=("risk_practice",), stages=("full",), brief=BenchmarkBriefInput(
                 topic="Emergency fund before trading", topic_key="emergency_fund",
                 format_key="financial_infographic", platform="whatsapp", aspect="4:5", calc_kind="emergency_fund",
                 calc_inputs={"monthly_expenses": 40000.0, "months": 6.0})),
        dict(deliverable_id="D05", title="Carousel: position sizing in four steps", category="carousel",
             format_key="carousel", production_pipeline="carousel", platform="whatsapp", aspect="1:1",
             kind="carousel", production_topic=ps, knowledge_refs=("position_size", "sizing_each", "stop_placement"),
             stages=("full",), brief=BenchmarkBriefInput(
                 topic="Forex position sizing in four steps", format_key="carousel", platform="whatsapp",
                 aspect="1:1", units=4,
                 copy_override=_copy("d05", "Size each position in four steps",
                                     "Position size should follow from the distance to your stop-loss and the amount "
                                     "you are prepared to risk, not from how confident you feel.",
                                     ["Decide the amount you are prepared to lose on the trade.",
                                      "Place the stop-loss where the trade idea is proven wrong.",
                                      "Measure the distance from entry to the stop-loss.",
                                      "Size the position so that distance risks only the planned amount."],
                                     "Every trade then risks a similar, planned share of the account.",
                                     highlight="four steps"))),
        dict(deliverable_id="D06", title="YouTube thumbnail (16:9) for the long-form sample",
             category="youtube_thumbnail", format_key="youtube_thumbnail", production_pipeline="longform",
             platform="youtube", aspect="16:9", kind="thumbnail", production_topic=ps, content_of="D12",
             knowledge_refs=("sizing_each", "position_size"), stages=("full",), brief=BenchmarkBriefInput(
                 topic="Forex position sizing, step by step", format_key="youtube_thumbnail", platform="youtube",
                 aspect="16:9",
                 copy_override=_copy("d06", "Position sizing, step by step",
                                     "Position sizing links the distance to your stop-loss with the amount you are "
                                     "willing to risk.",
                                     ["Start from the amount you are prepared to lose.",
                                      "Measure the stop-loss distance.", "Let both decide the position size."],
                                     "Plan the size before you trade.", highlight="step by step"))),
        dict(deliverable_id="D07", title="YouTube thumbnail (9:16) for the faceless Short",
             category="youtube_thumbnail", format_key="youtube_thumbnail", production_pipeline="shorts",
             platform="youtube", aspect="9:16", kind="thumbnail",
             production_topic="Stop-loss basics for forex beginners",
             content_of="D09", knowledge_refs=("stop_placement", "stop_loss"), stages=("full",),
             brief=BenchmarkBriefInput(
                 topic="Forex stop-loss placement", format_key="youtube_thumbnail", platform="youtube",
                 aspect="9:16",
                 copy_override=_copy("d07", "Where to place a stop-loss",
                                     "Place a stop-loss where your trade idea is proven wrong, not at a distance "
                                     "chosen only to feel comfortable.",
                                     ["Decide the level before you open the trade.",
                                      "Tie it to the trade idea.", "Keep the decision written down."],
                                     "Plan the exit before the entry.", highlight="stop-loss"))),
        dict(deliverable_id="D08", title="Motion graphic: a trading plan and a journal", category="motion_graphic",
             format_key="motion_graphic", production_pipeline="shorts", platform="youtube", aspect="9:16",
             kind="video", production_topic="Trading plan basics for forex beginners",
             knowledge_refs=("trading_plan",), stages=("full",), brief=BenchmarkBriefInput(
                 topic="Forex trade journal habits", format_key="motion_graphic", platform="youtube", aspect="9:16",
                 copy_override=_copy("d08", "Keep a trading plan and a journal",
                                     "A written trading plan and a trade journal help you review decisions and avoid "
                                     "emotional, unplanned trades.",
                                     ["Write the plan before the trade.", "Record each decision in a journal.",
                                      "Review the journal to avoid emotional, unplanned trades."],
                                     "Review decisions, not just results.", highlight="plan and a journal"))),
        dict(deliverable_id="D09", title="Faceless Short: placing a stop-loss", category="faceless_short",
             format_key="faceless_short", production_pipeline="shorts", platform="youtube", aspect="9:16",
             kind="video", production_topic="Stop-loss basics for forex beginners", narration_max_chars=900,
             knowledge_refs=("stop_loss", "stop_placement"), stages=("full",), brief=BenchmarkBriefInput(
                 topic="Forex stop-loss placement", format_key="faceless_short", platform="youtube", aspect="9:16",
                 copy_override=_copy("d09", "Placing a stop-loss",
                                     "A stop-loss order closes a position at a pre-set level to limit a loss, "
                                     "although fast markets can fill it at a worse price.",
                                     ["Decide the level before you open the trade.",
                                      "Place it where the trade idea is proven wrong.",
                                      "Do not pick a distance only to feel comfortable.",
                                      "Fast markets can fill it at a worse price."],
                                     "Plan the exit before the entry.", highlight="stop-loss"))),
        dict(deliverable_id="D10", title="Presenter Short: your loss limit comes first", category="presenter_short",
             format_key="presenter_short", production_pipeline="shorts", platform="youtube", aspect="9:16",
             kind="video", production_topic=rm, narration_max_chars=NARRATION_SAMPLE_MAX_CHARS,
             presenter_max_chars=PRESENTER_SCRIPT_MAX_CHARS,
             knowledge_refs=("risk_per_trade", "stop_loss", "position_size", "leverage"), stages=("smoke", "full"),
             brief=BenchmarkBriefInput(
                 topic="Forex beginner loss limits", format_key="presenter_short", platform="youtube",
                 aspect="9:16",
                 copy_override=_copy("d10", "Your loss limit comes first",
                                     "Risk management means deciding in advance how much of your trading capital you "
                                     "are prepared to lose on a single trade.",
                                     ["Decide the limit in advance.", "Use a stop-loss to act on it.",
                                      "Size the position from the stop distance."],
                                     "Limit first, trade second.", highlight="comes first"))),
        dict(deliverable_id="D11", title="Hybrid presenter + B-roll Short: leverage and a small move",
             category="hybrid_short", format_key="hybrid_short", production_pipeline="shorts", platform="youtube",
             aspect="9:16", kind="video", production_topic="Leverage basics for forex beginners",
             narration_max_chars=900, presenter_max_chars=PRESENTER_SCRIPT_MAX_CHARS,
             knowledge_refs=("leverage_practice", "leverage", "position_size"), stages=("full",),
             brief=BenchmarkBriefInput(
                 topic="Forex leverage and loss size", format_key="hybrid_short", platform="youtube", aspect="9:16",
                 copy_override=_copy("d11", "How leverage changes a small move",
                                     "A small move against a highly leveraged position can remove a large share of the "
                                     "account in a short time.",
                                     ["Leverage increases both potential gains and potential losses.",
                                      "A small price move can cause a large loss.",
                                      "Size positions from the stop distance and the planned loss."],
                                     "Know the loss before you use leverage.", highlight="small move"))),
        dict(deliverable_id="D12", title="Long-form educational sample: position sizing step by step",
             category="longform", format_key="longform_education", production_pipeline="longform",
             platform="youtube", aspect="16:9", kind="video", production_topic=ps, narration_max_chars=3000,
             knowledge_refs=("risk_per_trade", "stop_loss", "stop_placement", "position_size", "leverage",
                             "trading_plan", "sizing_each"), stages=("full",), brief=BenchmarkBriefInput(
                 topic="Forex position sizing, step by step", format_key="longform_education", platform="youtube",
                 aspect="16:9",
                 copy_override=_copy("d12", "Position sizing for beginners, step by step",
                                     "Position sizing links the distance to your stop-loss with the amount you are "
                                     "willing to risk, so every trade risks a similar, planned share of the account.",
                                     ["Risk management means deciding the loss limit before the trade.",
                                      "A stop-loss order closes a position at a pre-set level to limit a loss.",
                                      "Place the stop-loss where the trade idea is proven wrong.",
                                      "Position size follows from the stop distance and the planned loss.",
                                      "Leverage increases both potential gains and potential losses.",
                                      "A written plan and a trade journal help you review decisions."],
                                     "Every trade then risks a similar, planned share of the account.",
                                     highlight="step by step"))),
    ]
    steps = {"static_graphic": _STATIC, "financial_infographic": _STATIC, "carousel": _STATIC,
             "youtube_thumbnail": _STATIC, "motion_graphic": _video(narration=False, presenter=False),
             "faceless_short": _video(narration=True, presenter=False),
             "presenter_short": _video(narration=True, presenter=True, artwork=False),
             "hybrid_short": _video(narration=True, presenter=True),
             "longform": _video(narration=True, presenter=False)}
    variant = {"static_graphic": "creative-lab static; layout family chosen per batch (no near-duplicate)",
               "financial_infographic": "creative-lab infographic; chart from a verified calculation",
               "carousel": "creative-lab carousel; 4 slides", "youtube_thumbnail": "creative-lab thumbnail",
               "motion_graphic": "creative-lab motion graphic (unvoiced, synthetic music bed)",
               "faceless_short": "creative-lab faceless Short (narrated scenes)",
               "presenter_short": "creative-lab presenter Short + composer presenter_short sample",
               "hybrid_short": "creative-lab hybrid presenter + B-roll Short",
               "longform": "creative-lab long-form educational video"}
    out = []
    for r in rows:
        lo, hi = _bounds(r["format_key"], r["platform"]) if r["kind"] == "video" else (None, None)
        cmp_ = dict(fin)
        if r["deliverable_id"] == "D04":
            cmp_["numbers"] = ("only figures of the verified calculation (media.creative.finance, emergency_fund; "
                               "illustrative stated assumptions, INR), never market data")
            cmp_["copy"] = "creative-lab playbook copy (SANDBOX_TEXT_PENDING_COMPLIANCE_REVIEW)"
        else:
            cmp_["copy"] = "caller copy from approved knowledge (CALLER_SCRIPT_PENDING_HUMAN_REVIEW)"
        out.append(BenchmarkDeliverable(**{**r, "steps": steps[r["category"]], "variant": variant[r["category"]],
                                  "workflow_id": WORKFLOW[r["production_pipeline"]], "min_duration_ms": lo,
                                  "max_duration_ms": hi, "compliance": cmp_,
                                  "knowledge_refs": tuple(KNOWLEDGE[k] for k in r["knowledge_refs"])}))
    return tuple(out)


# The composed presenter Short of a mock run (``/sandbox/v1/creative/production/render``, format
# ``presenter_short``): section 0 is narrated by the narration sample (L2), section 1 is the presenter sample (L3),
# section 2 is the on-screen disclosure. Every sentence comes from the approved knowledge items of D10.
COMPOSED_SECTIONS = (
    {"kind": "hook", "heading": "Your loss limit comes first",
     "text": "Before you open a forex trade, decide how much of your trading capital you are prepared to lose on "
             "that single trade. A stop-loss order closes a position at a pre-set level to limit a loss, although "
             "fast markets can fill it at a worse price."},
    {"kind": "presenter", "heading": "Size from the stop", "speaker": "Presenter",
     "text": "Position size should follow from the distance to your stop-loss and the amount you are prepared to "
             "risk, not from how confident you feel. Leverage increases both potential gains and potential losses."},
    {"kind": "disclosure", "text": DISCLAIMER},
)


def _samples() -> tuple[BenchmarkSample, ...]:
    return (
        BenchmarkSample(sample_id="L1", deliverable_id="D01", op="artwork_image", role="text", width=1024, height=1024,
               live_provider="openai",
               text="Abstract calm geometric shapes in deep blue and teal tones, soft gradients, generous negative "
                    "space; no text, no numbers, no people, no logos, no currency symbols, no charts.",
               note="one image request (low quality, 1024x1024: a documented provider size); the stored image is "
                    "the artwork graphic of D01"),
        BenchmarkSample(sample_id="L2", deliverable_id="D10", op="narration", role="narration", section_index=0,
               text=COMPOSED_SECTIONS[0]["text"], max_chars=NARRATION_SAMPLE_MAX_CHARS, live_provider="elevenlabs",
               note="one short narration request (section 0 of the composed video)"),
        BenchmarkSample(sample_id="L3", deliverable_id="D10", op="presenter", role="presenter", section_index=1,
               aspect="9:16", text=COMPOSED_SECTIONS[1]["text"], max_chars=PRESENTER_SCRIPT_MAX_CHARS,
               live_provider="heygen",
               note="one short presenter clip (section 1); the script is bounded so its billable bound is ONE "
                    "60 s increment"),
        BenchmarkSample(sample_id="L4", deliverable_id="D10", op="composed_video", role="local",
               note="the composer's presenter_short over the stored narration (L2) and presenter clip (L3); local "
                    "FFmpeg, no provider call; stored and previewable through the authorized media proxy"),
    )


def _build() -> BenchmarkDefinition:
    smoke = BenchmarkStage(stage="smoke", deliverables=("D01", "D10"), samples=("L1", "L2", "L3", "L4"), live="DEFINED",
                           note="mock run: the graphic and the presenter Short. Real run: a graphic, a thumbnail, a faceless "
                                "Short, a presenter Short and one Hindi speech")
    full = BenchmarkStage(stage="full", deliverables=tuple(f"D{i:02d}" for i in range(1, 13)),
                          samples=("L1", "L2", "L3", "L4"), live="DEFINED",
                          note="mock run: all twelve deliverables. Real run: all ten kinds of content; a piece the "
                               "smoke stage made is used again")
    d = BenchmarkDefinition(
        niche=NICHE, deliverables=_deliverables(), samples=_samples(), stages=(smoke, full),
        pieces=tuple(BenchmarkPiece(
            **{k: getattr(p, k) for k in ("piece_id", "title", "category", "format", "platform", "aspect", "topic", "knowledge",
                                          "stage", "language")}, most=BenchmarkMost(**asdict(p.most))) for p in PIECES),
        composed_script={"script_id": "bm41-d10-composed", "title": "Your loss limit comes first",
                         "brand_name": "", "cta": "Save this before your next trade",
                         "sections": list(COMPOSED_SECTIONS), "language": "en"},
        rules=("Copy only from approved brand knowledge (knowledge_refs) or a verified calculation; numbers only "
               "from verified inputs, anything else withheld.",
               "Educational content with the finance disclaimer; the claim ledger and compliance rules run on every "
               "brief (a failure refuses the brief, it is never bypassed).",
               "Every provider request goes through the single provider gateway; mock mode uses the mock provider "
               "and every output is synthetic: true.",
               "Live mode checks every activation record, approved cap and remaining budget BEFORE anything is "
               "submitted, never raises a limit, never buys the same thing twice and never retries an uncertain charge.",
               "No publication and no platform upload: YouTube stays read-only; thumbnails are produced, never "
               "uploaded.",
               "Human acceptance is always PENDING: code never records it."))
    return d.model_copy(update={"definition_sha256": digest(d)})


def digest(d: BenchmarkDefinition) -> str:
    body = d.model_dump(mode="json")
    body.pop("definition_sha256", None)
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


@lru_cache(maxsize=1)
def definition() -> BenchmarkDefinition:
    return _build()


def stage_deliverables(stage: str) -> tuple[BenchmarkDeliverable, ...]:
    d = definition()
    return tuple(d.deliverable(x) for x in d.stage(stage).deliverables)


__all__ = ["BenchmarkBriefInput", "BenchmarkDefinition", "BenchmarkDeliverable", "BenchmarkSample", "BenchmarkStage",
           "BenchmarkStep", "COMPOSED_SECTIONS", "DISCLAIMER", "KNOWLEDGE", "NARRATION_SAMPLE_MAX_CHARS", "NICHE",
           "PRESENTER_SCRIPT_MAX_CHARS", "SCHEMA_ID", "STAGES", "VERSION", "WORKFLOW", "definition", "digest",
           "stage_deliverables"]
