"""Synthetic step outputs for render samples and tests (Batch 7 lane C, sandbox, pre-T00).

Runs the *real* W09 / W08 / W10 step handlers (A18 C022 storyboard, A21 C031 captions, A20 C056 cover variants,
A18 C023 concept, A15 C026 copy deck, A20 C024 design) on a fixed synthetic educational topic, with a permissive
runtime that records tools. Everything here is synthetic: no brand profile, no client data, no provider call.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

SYNTHETIC_TOPIC = "compound interest"
SYNTHETIC_TITLE = "Compound interest: a short explainer (SYNTHETIC SAMPLE)"

TOPIC_BANK: tuple[dict[str, Any], ...] = (
    {"topic": "compound interest", "title": "Compound interest: a short explainer (SYNTHETIC SAMPLE)",
     "keywords": ("compound", "interest"), "financial": True,
     "beats": [("hook", "Compound interest means interest earns interest."),
               ("point", "Each period, interest is added to the balance."),
               ("point", "The next period's interest is computed on the larger balance."),
               ("point", "Time matters more than the starting amount."),
               ("closing", "Review the basics before you decide."),
               ("disclosure", "Educational content only. Not financial advice.")],
     "copy_points": [("Interest on interest", "Compound interest adds each period's interest to the balance."),
                     ("Time", "A longer period gives compounding more steps."),
                     ("Rate", "A higher rate grows the balance faster each period.")]},
    {"topic": "emergency fund", "title": "Emergency fund basics (SYNTHETIC SAMPLE)",
     "keywords": ("emergency", "fund", "savings"), "financial": True,
     "beats": [("hook", "An emergency fund keeps you prepared for unexpected costs."),
               ("point", "Save three to six months of essential expenses."),
               ("point", "Keep funds in a liquid, low-risk account."),
               ("point", "Automate a fixed monthly transfer so it builds without effort."),
               ("closing", "Start small and build over time."),
               ("disclosure", "Educational content only. Not financial advice.")],
     "copy_points": [("Target amount", "Three to six months of essential expenses is a common guideline."),
                     ("Liquidity", "The fund should be in an account you can access quickly."),
                     ("Automation", "Set up automatic transfers so the balance grows steadily.")]},
    {"topic": "rupee cost averaging", "title": "Rupee cost averaging explained (SYNTHETIC SAMPLE)",
     "keywords": ("rupee", "cost", "averaging", "SIP"), "financial": True,
     "beats": [("hook", "Rupee cost averaging reduces the impact of market swings."),
               ("point", "Invest a fixed amount at regular intervals."),
               ("point", "You buy more units when prices are low."),
               ("point", "Over time the average cost per unit can be lower than the average price."),
               ("closing", "Consistency matters more than timing."),
               ("disclosure", "Educational content only. Not financial advice.")],
     "copy_points": [("Fixed amount", "Invest the same rupee amount every period."),
                     ("More units at low prices", "When prices drop you buy more units for the same money."),
                     ("Discipline", "Regular investing removes the need to predict market moves.")]},
    {"topic": "power of starting early", "title": "Why starting early matters (SYNTHETIC SAMPLE)",
     "keywords": ("early", "investing", "time"), "financial": True,
     "beats": [("hook", "The earlier you start investing, the more time your money has to grow."),
               ("point", "A five-year head start can double the final amount."),
               ("point", "Compounding needs time to build momentum."),
               ("point", "Even small amounts grow meaningfully over decades."),
               ("closing", "Start with what you can; time does the heavy lifting."),
               ("disclosure", "Educational content only. Not financial advice.")],
     "copy_points": [("Head start", "Starting five years sooner can double your ending balance."),
                     ("Momentum", "Compounding accelerates as the base grows."),
                     ("Small starts", "Even modest amounts grow large given enough time.")]},
    {"topic": "understanding risk and return", "title": "Risk and return: the basics (SYNTHETIC SAMPLE)",
     "keywords": ("risk", "return", "portfolio"), "financial": True,
     "beats": [("hook", "Higher expected returns come with higher risk."),
               ("point", "Risk means the range of possible outcomes widens."),
               ("point", "Diversification can reduce risk without proportionally reducing return."),
               ("point", "Your time horizon determines how much risk you can absorb."),
               ("closing", "Match risk to your personal timeline and comfort."),
               ("disclosure", "Educational content only. Not financial advice.")],
     "copy_points": [("Trade-off", "Higher expected returns come with wider swings."),
                     ("Diversification", "Spreading investments can lower overall risk."),
                     ("Time horizon", "A longer horizon lets you ride out short-term volatility.")]},
)


class _RT:
    def __init__(self) -> None:
        self.used: list[str] = []

    def use_tool(self, name: str) -> None:
        self.used.append(name)

    def generate(self, prompt: str) -> Any:  # local synthetic text (no provider, no gateway): labelled synthetic
        return SimpleNamespace(output=f"[synthetic] {prompt}", synthetic=True, units=1)


def _topic_beats(topic_entry: dict[str, Any], long: bool) -> tuple[Any, ...]:
    from brain_nexus.agents.central_brain.skills_video import ScriptBeat

    texts = list(topic_entry["beats"])
    if long:
        texts = texts[:1] + [(k, f"Part {i}: {t}") for i, (k, t) in enumerate(texts[1:4] * 2, start=1)] + texts[4:]
    floor = 8.0 if long else 2.0
    return tuple(ScriptBeat(beat_id=f"b{i}", kind=k, text=t, support=("synthetic:sample",),
                            est_seconds=round(max(floor, len(t.split()) / 2.5), 1))
                 for i, (k, t) in enumerate(texts, start=1))


def _topic_copy_points(topic_entry: dict[str, Any]) -> tuple[Any, ...]:
    from brain_nexus.agents.central_brain.skills_creative import CopyPoint

    return tuple(CopyPoint(item_id=f"k{i}", title=t, text=d)
                 for i, (t, d) in enumerate(topic_entry["copy_points"], start=1))


def _beats(long: bool) -> tuple[Any, ...]:
    from brain_nexus.agents.central_brain.skills_video import ScriptBeat

    texts = [("hook", "Compound interest means interest earns interest."),
             ("point", "Each period, interest is added to the balance."),
             ("point", "The next period's interest is computed on the larger balance."),
             ("point", "Time matters more than the starting amount."),
             ("closing", "Review the basics before you decide."),
             ("disclosure", "Educational content only. Not financial advice.")]
    if long:
        texts = texts[:1] + [(k, f"Part {i}: {t}") for i, (k, t) in enumerate(texts[1:4] * 2, start=1)] + texts[4:]
    # Batch 8 lane C: long-form beats carry narration-length timing (>= 8 s each, ~72 s in total) so the full W08
    # sample meets the PROPOSED long-form minimum (61 s); the Batch 7 script timed at ~32 s could never pass C063.
    floor = 8.0 if long else 2.0
    return tuple(ScriptBeat(beat_id=f"b{i}", kind=k, text=t, support=("synthetic:sample",),
                            est_seconds=round(max(floor, len(t.split()) / 2.5), 1))
                 for i, (k, t) in enumerate(texts, start=1))


def w09_outputs() -> tuple[Any, Any, Any]:
    """(StoryboardOutput, CaptionOutput, CoverOutput) for a vertical Short, from the W09 handlers."""
    from brain_nexus.agents.central_brain import skills_video as v

    beats = _beats(False)
    sb = v.storyboard(_RT(), v.StoryboardInput(title=SYNTHETIC_TITLE, beats=beats, brand_style=(),
                                              profile=dict(v.SHORTS_PROFILE))).output
    cap = v.caption_qa(_RT(), v.CaptionInput(beats=beats, shots=sb.shots, rules=dict(v.CAPTION_RULES))).output
    cover = v.cover_variants(_RT(), v.CoverInput(title=SYNTHETIC_TITLE, topic=SYNTHETIC_TOPIC,
                                                 keywords=("compound", "interest"), brand_style=(),
                                                 profile=dict(v.SHORTS_PROFILE))).output
    return sb, cap, cover


def w08_outputs() -> tuple[Any, Any, Any]:
    """(StoryboardOutput, CaptionOutput, CoverOutput) for a 16:9 long-form video, from the W08 handlers."""
    from brain_nexus.agents.central_brain import skills_longform as lf
    from brain_nexus.agents.central_brain import skills_video as v

    beats = _beats(True)
    sb = lf.longform_storyboard(_RT(), v.StoryboardInput(title=SYNTHETIC_TITLE, beats=beats, brand_style=(),
                                                         profile=dict(lf.LONGFORM_PROFILE))).output
    cap = v.caption_qa(_RT(), v.CaptionInput(beats=beats, shots=sb.shots, rules=dict(v.CAPTION_RULES))).output
    cover = v.cover_variants(_RT(), v.CoverInput(title=SYNTHETIC_TITLE, topic=SYNTHETIC_TOPIC,
                                                 keywords=("compound", "interest"), brand_style=(),
                                                 profile=dict(lf.THUMBNAIL_PROFILE))).output
    return sb, cap, cover


def w10_design(fmt: str = "static_post", platform: str = "whatsapp") -> Any:
    """A W10 ``DesignOutput`` (A20 C024) from the concept (C023) and copy deck (C026) handlers."""
    from brain_nexus.agents.central_brain import skills_creative as c

    pts = (c.CopyPoint(item_id="k1", title="Interest on interest",
                       text="Compound interest adds each period's interest to the balance."),
           c.CopyPoint(item_id="k2", title="Time", text="A longer period gives compounding more steps."),
           c.CopyPoint(item_id="k3", title="Rate", text="A higher rate grows the balance faster each period."))
    prof = c.profile_for(platform, fmt)
    concept = c.visual_concept(_RT(), c.ConceptInput(
        title=SYNTHETIC_TITLE, topic=SYNTHETIC_TOPIC, platform=platform, format=fmt, profile=prof, brand_style=(),
        point_ids=tuple(p.item_id for p in pts), financial=True, audience_available=False)).output
    deck = c.copy_deck(_RT(), c.CopyInput(title=SYNTHETIC_TITLE, topic=SYNTHETIC_TOPIC, platform=platform, format=fmt,
                                          slide_plan=concept.slide_plan, points=pts, financial=True,
                                          caption_limit_chars=1000)).output
    return c.design_assets(_RT(), c.DesignInput(
        title=deck.title, format=fmt, profile=prof, palette=concept.palette, typography=concept.typography,
        mood=concept.mood, imagery=concept.imagery, slides=deck.slides, concept_sha256=concept.concept_sha256,
        copy_sha256=deck.copy_sha256)).output


def w09_for_topic(topic_entry: dict[str, Any]) -> tuple[Any, Any, Any]:
    from brain_nexus.agents.central_brain import skills_video as v

    beats = _topic_beats(topic_entry, False)
    sb = v.storyboard(_RT(), v.StoryboardInput(title=topic_entry["title"], beats=beats, brand_style=(),
                                              profile=dict(v.SHORTS_PROFILE))).output
    cap = v.caption_qa(_RT(), v.CaptionInput(beats=beats, shots=sb.shots, rules=dict(v.CAPTION_RULES))).output
    cover = v.cover_variants(_RT(), v.CoverInput(title=topic_entry["title"], topic=topic_entry["topic"],
                                                 keywords=tuple(topic_entry["keywords"][:2]), brand_style=(),
                                                 profile=dict(v.SHORTS_PROFILE))).output
    return sb, cap, cover


def w08_for_topic(topic_entry: dict[str, Any]) -> tuple[Any, Any, Any]:
    from brain_nexus.agents.central_brain import skills_longform as lf
    from brain_nexus.agents.central_brain import skills_video as v

    beats = _topic_beats(topic_entry, True)
    sb = lf.longform_storyboard(_RT(), v.StoryboardInput(title=topic_entry["title"], beats=beats, brand_style=(),
                                                         profile=dict(lf.LONGFORM_PROFILE))).output
    cap = v.caption_qa(_RT(), v.CaptionInput(beats=beats, shots=sb.shots, rules=dict(v.CAPTION_RULES))).output
    cover = v.cover_variants(_RT(), v.CoverInput(title=topic_entry["title"], topic=topic_entry["topic"],
                                                 keywords=tuple(topic_entry["keywords"][:2]), brand_style=(),
                                                 profile=dict(lf.THUMBNAIL_PROFILE))).output
    return sb, cap, cover


def w10_for_topic(topic_entry: dict[str, Any], fmt: str = "static_post",
                  platform: str = "whatsapp") -> Any:
    from brain_nexus.agents.central_brain import skills_creative as c

    pts = _topic_copy_points(topic_entry)
    prof = c.profile_for(platform, fmt)
    concept = c.visual_concept(_RT(), c.ConceptInput(
        title=topic_entry["title"], topic=topic_entry["topic"], platform=platform, format=fmt, profile=prof,
        brand_style=(), point_ids=tuple(p.item_id for p in pts), financial=topic_entry.get("financial", True),
        audience_available=False)).output
    deck = c.copy_deck(_RT(), c.CopyInput(title=topic_entry["title"], topic=topic_entry["topic"], platform=platform,
                                          format=fmt, slide_plan=concept.slide_plan, points=pts,
                                          financial=topic_entry.get("financial", True),
                                          caption_limit_chars=1000)).output
    return c.design_assets(_RT(), c.DesignInput(
        title=deck.title, format=fmt, profile=prof, palette=concept.palette, typography=concept.typography,
        mood=concept.mood, imagery=concept.imagery, slides=deck.slides, concept_sha256=concept.concept_sha256,
        copy_sha256=deck.copy_sha256)).output


__all__ = ["SYNTHETIC_TITLE", "SYNTHETIC_TOPIC", "TOPIC_BANK",
           "w08_for_topic", "w08_outputs", "w09_for_topic", "w09_outputs",
           "w10_design", "w10_for_topic"]
