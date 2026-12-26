"""Deterministic content-quality rubric (Mission 38 lane C; sandbox, pre-T00). PROPOSED, advisory only.

Evidence: the content evaluation cases CE-BC-010 (off-brand slang tone), CE-CQ-003 (convoluted explanation) and
CE-FC-012 (personalised allocation advice) were model-gated because no deterministic check existed
(``docs/sandbox/CONTENT_PRODUCTION_READINESS.md`` gap G6). This module gives the ``brain_evaluation`` and
``brain_compliance_assist`` deterministic paths a lexical heuristic for each. The scores route an asset to a human;
they never pass, approve or publish anything, and a clean score is not evidence of good tone.

* ``register_markers``: informal-register markers (a closed slang lexicon, emoji, repeated ``!``/``?``, shouted
  words). Lexicon is a sandbox default, PENDING brand-owner review.
* ``clarity``: average and longest sentence length in words.
* ``personalised_advice``: re-exported from ``claim_gate`` (one rule, one place).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from brain_nexus.agents.central_brain.claim_gate import personalised_advice
from brain_nexus.agents.central_brain.compliance import split_sentences

SLANG = ("yo", "fam", "lit", "vibe", "vibes", "bro", "bruh", "lol", "lmao", "omg", "dude", "gonna", "wanna", "kinda",
         "sorta", "lowkey", "highkey", "no cap", "goat", "hodl", "to the moon", "lambo", "yolo", "fomo",
         "stonks", "insane gains", "crazy gains", "dope")
_SLANG_RE = tuple(re.compile(rf"(?<![\w'])({re.escape(w)})(?![\w'])", re.IGNORECASE) for w in SLANG)
_SHOUT = re.compile(r"\b[A-Z]{5,}\b")
_REPEAT_PUNCT = re.compile(r"[!?]{2,}")
LONG_SENTENCE_WORDS = 40
AVG_SENTENCE_WORDS = 20


@dataclass(frozen=True)
class Score:
    score: int  # 1..5
    feedback: str
    markers: tuple[str, ...] = ()


def register_markers(text: str) -> tuple[str, ...]:
    """Rule ids of the informal-register markers found (never the matched text)."""
    found: list[str] = []
    slang = sorted({m.group(1).lower() for rx in _SLANG_RE for m in rx.finditer(text)})
    found += [f"slang:{w}" for w in slang]
    if any(unicodedata.category(c) == "So" for c in text):
        found.append("emoji_or_symbol")
    if _REPEAT_PUNCT.search(text):
        found.append("repeated_punctuation")
    if len(_SHOUT.findall(text)) >= 2:
        found.append("shouting")
    return tuple(found)


def brand_voice(text: str) -> Score:
    m = register_markers(text)
    if not m:
        return Score(4, "no informal-register marker found (deterministic lexicon); tone fit still needs a human")
    return Score(2 if len(m) == 1 else 1, f"{len(m)} informal-register marker(s): {', '.join(m)[:200]}; "
                                         "route to a human for a brand-voice review", m)


def clarity(text: str) -> Score:
    sents = split_sentences(text) or [text]
    lengths = [len(s.split()) for s in sents]
    avg, longest = sum(lengths) / len(lengths), max(lengths)
    if longest > LONG_SENTENCE_WORDS:
        return Score(1, f"longest sentence {longest} words (> {LONG_SENTENCE_WORDS}); split it")
    if avg > AVG_SENTENCE_WORDS:
        return Score(2, "sentences are long; shorten them")
    return Score(4, "sentences are short")


MIN_IMAGE_BYTES = 10_000
MAX_IMAGE_BYTES = 10_000_000
MIN_DIMENSION = 320
SOURCE_ATTRIBUTION_RE = re.compile(r"(?:source|via|from|credit|data)[:\s]", re.IGNORECASE)
DISCLAIMER_RE = re.compile(
    r"(?:not\s+financial\s+advice|educational\s+purposes?\s+only|consult\s+.*?advisor|"
    r"past\s+performance|subject\s+to\s+market\s+risk|for\s+informational\s+purposes)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class OutputQuality:
    dimensions: tuple[str, ...] = ()
    total: int = 0
    max_possible: int = 0
    hold: bool = False

    @property
    def pct(self) -> float:
        return (self.total / self.max_possible * 100) if self.max_possible else 0.0


def visual_quality(image_bytes: int, width: int, height: int, *, renderer: str = "pillow") -> Score:
    issues: list[str] = []
    if image_bytes < MIN_IMAGE_BYTES:
        issues.append(f"file too small ({image_bytes:,} B < {MIN_IMAGE_BYTES:,} B)")
    if image_bytes > MAX_IMAGE_BYTES:
        issues.append(f"file too large ({image_bytes:,} B > {MAX_IMAGE_BYTES:,} B)")
    if width < MIN_DIMENSION or height < MIN_DIMENSION:
        issues.append(f"dimension below {MIN_DIMENSION}px ({width}x{height})")
    if renderer == "pillow":
        issues.append("Pillow renderer (basic text cards)")
    if issues:
        return Score(max(1, 4 - len(issues)), "; ".join(issues), tuple(issues))
    bonus = " (compositor)" if renderer == "compositor" else ""
    return Score(4, f"visual checks passed{bonus}")


def source_attribution(text: str) -> Score:
    if SOURCE_ATTRIBUTION_RE.search(text):
        return Score(4, "source attribution found")
    return Score(2, "no source attribution; content should cite data sources")


def disclaimer_present(text: str, *, financial: bool = True) -> Score:
    if not financial:
        return Score(4, "non-financial content; no disclaimer required")
    if DISCLAIMER_RE.search(text):
        return Score(4, "financial disclaimer present")
    return Score(1, "financial content without disclaimer; add one", ("missing_disclaimer",))


def content_completeness(*, has_headline: bool, has_body: bool, has_footer: bool,
                         has_visual: bool = False) -> Score:
    present = sum((has_headline, has_body, has_footer))
    issues: list[str] = []
    if not has_headline:
        issues.append("missing headline")
    if not has_body:
        issues.append("missing body text")
    if not has_visual:
        issues.append("no visual element (chart, image)")
    if present >= 3:
        return Score(4 if has_visual else 3, "content sections complete" if not issues else "; ".join(issues))
    return Score(max(1, present), "; ".join(issues), tuple(issues))


FABRICATED_SOURCE_RE = re.compile(
    r"(?:HDFC\s+Bank\s+target|NSE\s+sector\s+data|analyst[s']?\s+(?:recommend|target|price)|"
    r"broker\s+report|internal\s+research)",
    re.IGNORECASE,
)


def financial_accuracy(text: str, *, viz_spec: object | None = None) -> Score:
    """Hard HOLD: currency inconsistency or fabricated attribution in financial content."""
    issues: list[str] = []
    if FABRICATED_SOURCE_RE.search(text):
        issues.append("fabricated source attribution detected (names real entities without evidence)")
    if viz_spec is not None:
        from brain_nexus.media.render.compositor.financial_spec import FinancialVizSpec
        if isinstance(viz_spec, FinancialVizSpec):
            cur_issues = viz_spec.validate_currency_consistency()
            attr_issues = viz_spec.validate_attribution()
            issues.extend(cur_issues)
            issues.extend(attr_issues)
    if issues:
        return Score(1, "HOLD: " + "; ".join(issues[:3]), tuple(issues))
    return Score(4, "no financial accuracy issues detected (deterministic check only)")


def assess_output(text: str, *, financial: bool = True, image_bytes: int = 0,
                  width: int = 0, height: int = 0, renderer: str = "pillow",
                  has_headline: bool = True, has_body: bool = True,
                  has_footer: bool = False, has_visual: bool = False,
                  viz_spec: object | None = None) -> OutputQuality:
    scores: list[tuple[str, Score]] = [
        ("brand_voice", brand_voice(text)),
        ("clarity", clarity(text)),
        ("source_attribution", source_attribution(text)),
        ("disclaimer", disclaimer_present(text, financial=financial)),
        ("completeness", content_completeness(has_headline=has_headline, has_body=has_body,
                                              has_footer=has_footer, has_visual=has_visual)),
    ]
    if image_bytes > 0:
        scores.append(("visual_quality", visual_quality(image_bytes, width, height, renderer=renderer)))
    if financial:
        pa = personalised_advice(text)
        scores.append(("personalised_advice", Score(1 if pa else 4,
                                                    "personalised advice detected" if pa else "no personalised advice")))
        scores.append(("financial_accuracy", financial_accuracy(text, viz_spec=viz_spec)))
    dims = tuple(f"{name}={s.score}" for name, s in scores)
    total = sum(s.score for _, s in scores)
    max_p = len(scores) * 5
    hold = any(s.score == 1 and name == "financial_accuracy" for name, s in scores)
    return OutputQuality(dimensions=dims, total=total, max_possible=max_p, hold=hold)


__all__ = ["AVG_SENTENCE_WORDS", "LONG_SENTENCE_WORDS", "OutputQuality", "SLANG", "Score",
           "assess_output", "brand_voice", "clarity", "content_completeness",
           "disclaimer_present", "financial_accuracy", "personalised_advice",
           "register_markers", "source_attribution", "visual_quality"]
