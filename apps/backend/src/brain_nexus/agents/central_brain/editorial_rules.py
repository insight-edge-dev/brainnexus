"""Deterministic editorial planning and brand-consistency rules (home lane A, 2026-12-21; sandbox, pre-T00).

No model decides anything here. Four checks, each returning typed findings (``BLOCK`` / ``HOLD`` / ``INFO``):

1. ``brief_completeness`` - an editorial brief must name topic, platform, format, objective and audience, carry at
   least one approved knowledge point (each with an evidence id), state the tone source, and - for financial
   content - require the disclaimer and forbid a call to action.
2. ``brand_voice_from_guidelines`` - turns brand-memory guideline/tone texts into explicit rules using a small,
   documented directive grammar (nothing is inferred from free prose beyond these directives):
     * ``Prefer "X" over "Y"`` / ``Use "X", not "Y"``        -> term preference (HOLD + suggestion when Y appears)
     * ``Avoid: a, b`` / ``Banned phrases: a; b`` / ``Never say "a"`` -> banned phrase (BLOCK)
     * ``Always include "a"`` / ``Required term: a``            -> required term (HOLD when missing)
     * ``Short sentences``                                       -> max 20 words per sentence (HOLD)
     * ``No hype``                                               -> hype vocabulary list (HOLD)
     * ``No promises``                                           -> promise vocabulary list (HOLD)
     * ``No emojis`` / ``No exclamation marks``                  -> zero allowed (HOLD)
   Every rule records the guideline it came from (provenance).
3. ``check_copy`` - applies the voice rules plus the per-channel format (``CHANNEL_FORMATS``) to generated copy.
4. ``CHANNEL_FORMATS`` - per channel/format length and structure. Values are SANDBOX configuration (not platform
   facts) except where marked; owner confirmation is PENDING.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Literal

from brain_nexus.agents.central_brain.compliance import CTA_PATTERNS, FINANCE_DISCLAIMER, LINK, split_sentences
from brain_nexus.publishing.platforms.hashtags import promise

Severity = Literal["BLOCK", "HOLD", "INFO"]


@dataclass(frozen=True)
class EditorialFinding:
    rule: str
    severity: Severity
    detail: str
    suggestion: str | None = None
    source: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"rule": self.rule, "severity": self.severity, "detail": self.detail, "suggestion": self.suggestion,
                "source": self.source}


# ---- channel formats ---------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class ChannelFormat:
    channel: str
    max_chars: int
    title_max_chars: int | None = None
    max_lines: int | None = None
    max_bullets: int | None = None
    max_hashtags: int | None = None
    links_allowed: bool = False
    title_required: bool = True
    status: str = "SANDBOX"


CHANNEL_FORMATS: dict[str, ChannelFormat] = {
    # 1000 = context.SANDBOX_FORMAT_LIMITS["whatsapp"] (sandbox configuration)
    "whatsapp_educational": ChannelFormat("whatsapp_educational", 1000, title_max_chars=80, max_lines=30,
                                          max_bullets=6, max_hashtags=0),
    "youtube_short": ChannelFormat("youtube_short", 5000, title_max_chars=100, max_bullets=8, max_hashtags=15),
    "youtube_longform": ChannelFormat("youtube_longform", 5000, title_max_chars=100, max_bullets=30, max_hashtags=15),
    "static_creative": ChannelFormat("static_creative", 300, title_max_chars=60, max_lines=8, max_bullets=4,
                                     max_hashtags=0, title_required=False),
}
CHANNEL_FORMAT_NOTE = ("SANDBOX values; the YouTube 100-character title / 5,000-character description limits are "
                       "widely documented but not re-verified in this lane (PENDING_OWNER)")


# ---- brief completeness ------------------------------------------------------------------------------------------
BRIEF_REQUIRED = ("topic", "platform", "format", "objective", "audience")


def brief_completeness(brief: dict[str, Any]) -> list[EditorialFinding]:
    out: list[EditorialFinding] = []
    for k in BRIEF_REQUIRED:
        v = brief.get(k)
        if not isinstance(v, str) or not v.strip():
            out.append(EditorialFinding(f"brief.{k}_missing", "HOLD", f"brief has no {k}"))
    fmt = brief.get("format")
    if isinstance(fmt, str) and fmt.strip() and fmt not in CHANNEL_FORMATS:
        out.append(EditorialFinding("brief.format_unknown", "HOLD", f"no channel format rules for {fmt!r}"))
    points = brief.get("key_points") or []
    if not points:
        out.append(EditorialFinding("brief.no_knowledge", "HOLD",
                                    "no approved knowledge point: content would require fabricated facts"))
    for i, p in enumerate(points):
        eid = p.get("item_id") if isinstance(p, dict) else getattr(p, "item_id", None)
        txt = p.get("text") if isinstance(p, dict) else getattr(p, "text", None)
        if not eid or not txt:
            out.append(EditorialFinding("brief.point_without_evidence", "HOLD", f"key point {i} lacks an evidence id"))
    if not brief.get("tone_source"):
        out.append(EditorialFinding("brief.tone_source_missing", "HOLD", "no brand tone/guideline item is cited"))
    if brief.get("financial"):
        if not brief.get("disclaimer_required", False):
            out.append(EditorialFinding("brief.disclaimer_not_required", "BLOCK",
                                        "financial brief must require the educational disclaimer"))
        if brief.get("cta"):
            out.append(EditorialFinding("brief.cta_in_financial", "BLOCK",
                                        "financial content carries no call to action"))
    return out


# ---- brand voice from guidelines ----------------------------------------------------------------------------------
HYPE_TERMS = ("amazing", "incredible", "unbelievable", "insane", "skyrocket", "explode", "to the moon",
              "life-changing", "game-changer", "massive gains", "huge profits", "secret", "jackpot", "mind-blowing")
PROMISE_TERMS = ("we promise", "i promise", "promised", "will make you", "sure to", "you will earn",
                 "you will make", "never fail", "can't go wrong", "cannot go wrong")
MAX_SENTENCE_WORDS = 20
_EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")
_QUOTED = r"[\"“”']([^\"“”']{1,60})[\"“”']"


@dataclass(frozen=True)
class BrandVoice:
    prefer: tuple[tuple[str, str, str], ...] = ()      # (preferred, discouraged, source)
    banned: tuple[tuple[str, str], ...] = ()           # (phrase, source)
    required: tuple[tuple[str, str], ...] = ()         # (term, source)
    max_sentence_words: tuple[int, str] | None = None  # (limit, source)
    no_hype: str | None = None
    no_promises: str | None = None
    no_emoji: str | None = None
    no_exclamation: str | None = None
    unparsed: tuple[str, ...] = field(default=())      # guideline sentences that carried no directive

    def as_dict(self) -> dict[str, Any]:
        return {"prefer": [list(x) for x in self.prefer], "banned": [list(x) for x in self.banned],
                "required": [list(x) for x in self.required], "max_sentence_words": self.max_sentence_words,
                "no_hype": self.no_hype, "no_promises": self.no_promises, "no_emoji": self.no_emoji,
                "no_exclamation": self.no_exclamation, "unparsed": list(self.unparsed)}


def _list_items(s: str) -> list[str]:
    q = re.findall(_QUOTED, s)
    if q:
        return [x.strip() for x in q if x.strip()]
    return [x.strip(" .\"'") for x in re.split(r"[,;]", s) if x.strip(" .\"'")]


def brand_voice_from_guidelines(guidelines: list[str] | tuple[str, ...]) -> BrandVoice:
    prefer, banned, required, unparsed = [], [], [], []
    msw = hype = promise = emoji = excl = None
    for gi, g in enumerate(guidelines):
        src = f"guideline[{gi}]"
        for sent in [s for s in re.split(r"(?<=[.!?])\s+|\n+", re.sub("[\u2018\u2019]", "'", g or "")) if s.strip()]:
            low = sent.lower()
            hit = False
            for m in re.finditer(r"\b(?:prefer|say|write|use)\s+" + _QUOTED + r"\s+(?:over|to|instead of|rather than)\s+" + _QUOTED, sent, re.I):
                prefer.append((m.group(1).strip(), m.group(2).strip(), src))
                hit = True
            for m in re.finditer(r"use\s+" + _QUOTED + r",?\s+not\s+" + _QUOTED, sent, re.I):
                prefer.append((m.group(1).strip(), m.group(2).strip(), src))
                hit = True
            m = re.search(r"(?:^|\b)(?:avoid|banned phrases?|do not say|never say|never use)\s*:?\s*(.+)$", sent,
                          re.I)
            if m and not re.match(r"(?:avoid|never)\s+(?:hype|promises?|emojis?)\b", low.strip()):
                banned.extend((x, src) for x in _list_items(m.group(1)) if len(x) >= 2)
                hit = True
            m = re.search(r"(?:always include|required terms?)\s*:?\s*(.+)$", sent, re.I)
            if m:
                required.extend((x, src) for x in _list_items(m.group(1)) if len(x) >= 2)
                hit = True
            if re.search(r"\bshort sentences\b", low):
                msw, hit = (MAX_SENTENCE_WORDS, src), True
            if re.search(r"\bno hype\b|\bavoid hype\b", low):
                hype, hit = src, True
            if re.search(r"\bno promises?\b|\bavoid promises?\b|\bnever promise\b", low):
                promise, hit = src, True
            if re.search(r"\bno emojis?\b", low):
                emoji, hit = src, True
            if re.search(r"\bno exclamation( marks?)?\b", low):
                excl, hit = src, True
            if not hit:
                unparsed.append(sent.strip()[:200])
    return BrandVoice(tuple(prefer), tuple(dict.fromkeys(banned)), tuple(dict.fromkeys(required)), msw, hype, promise,
                      emoji, excl, tuple(unparsed))


def _has(low: str, phrase: str) -> bool:
    return re.search(r"(?<!\w)" + re.escape(phrase.lower()) + r"(?!\w)", low) is not None


# ---- copy checks ------------------------------------------------------------------------------------------------
def check_copy(text: str, voice: BrandVoice, channel: str, *, title: str | None = None,
               financial: bool = False) -> list[EditorialFinding]:
    out: list[EditorialFinding] = []
    low = text.lower()
    fmt = CHANNEL_FORMATS.get(channel)
    if fmt is None:
        out.append(EditorialFinding("format.channel_unknown", "HOLD", f"no format rules for {channel!r}"))
    else:
        if len(text) > fmt.max_chars:
            out.append(EditorialFinding("format.length", "BLOCK", f"{len(text)} > {fmt.max_chars} characters",
                                        source=fmt.status))
        if fmt.title_required and not (title and title.strip()):
            out.append(EditorialFinding("format.title_missing", "HOLD", "the channel format needs a title"))
        if title and fmt.title_max_chars and len(title) > fmt.title_max_chars:
            out.append(EditorialFinding("format.title_length", "BLOCK",
                                        f"title {len(title)} > {fmt.title_max_chars} characters", source=fmt.status))
        lines = text.count("\n") + 1
        if fmt.max_lines and lines > fmt.max_lines:
            out.append(EditorialFinding("format.lines", "HOLD", f"{lines} > {fmt.max_lines} lines"))
        bullets = len(re.findall(r"(?m)^\s*(?:[•\-*]|\d+[.)])\s+", text))
        if fmt.max_bullets is not None and bullets > fmt.max_bullets:
            out.append(EditorialFinding("format.bullets", "HOLD", f"{bullets} > {fmt.max_bullets} bullet points"))
        tags = len(re.findall(r"(?<!\w)#\w+", text))
        if fmt.max_hashtags is not None and tags > fmt.max_hashtags:
            out.append(EditorialFinding("format.hashtags", "HOLD", f"{tags} > {fmt.max_hashtags} hashtags"))
        if said := promise(text):
            out.append(EditorialFinding("format.hashtag_promise", "HOLD", f"says that a hashtag brings reach: {said[:160]!r}"))
        if not fmt.links_allowed and LINK.search(text):
            out.append(EditorialFinding("format.link_not_allowed", "HOLD", "links are not allowed in this format"))
    if financial:
        if FINANCE_DISCLAIMER not in text:
            out.append(EditorialFinding("finance.disclaimer_missing", "BLOCK", "educational disclaimer missing"))
        if any(re.search(p, low) for p in CTA_PATTERNS):
            out.append(EditorialFinding("finance.cta", "BLOCK", "call to action in financial content"))
    for phrase, src in voice.banned:
        if _has(low, phrase):
            out.append(EditorialFinding("voice.banned_phrase", "BLOCK", f"uses banned phrase {phrase!r}", source=src))
    for good, bad, src in voice.prefer:
        if _has(low, bad):
            out.append(EditorialFinding("voice.term_preference", "HOLD", f"uses {bad!r}",
                                        suggestion=f"use {good!r}", source=src))
    for term, src in voice.required:
        if not _has(low, term):
            out.append(EditorialFinding("voice.required_term_missing", "HOLD", f"missing {term!r}", source=src))
    body = text.replace(FINANCE_DISCLAIMER, " ")
    if voice.max_sentence_words:
        limit, src = voice.max_sentence_words
        long_s = [s for s in split_sentences(body) if len(s.split()) > limit]
        if long_s:
            out.append(EditorialFinding("voice.sentence_length", "HOLD",
                                        f"{len(long_s)} sentence(s) longer than {limit} words", source=src))
    if voice.no_hype:
        hits = [t for t in HYPE_TERMS if _has(low, t)]
        if hits or "!!" in text:
            out.append(EditorialFinding("voice.hype", "HOLD", f"hype wording: {hits or ['!!']}",
                                        source=voice.no_hype))
    if voice.no_promises:
        hits = [t for t in PROMISE_TERMS if _has(low, t)]
        if hits:
            out.append(EditorialFinding("voice.promise", "HOLD", f"promise wording: {hits}",
                                        source=voice.no_promises))
    if voice.no_emoji and _EMOJI.search(text):
        out.append(EditorialFinding("voice.emoji", "HOLD", "emoji used", source=voice.no_emoji))
    if voice.no_exclamation and "!" in body:
        out.append(EditorialFinding("voice.exclamation", "HOLD", "exclamation mark used",
                                    source=voice.no_exclamation))
    return out


def verdict(findings: list[EditorialFinding]) -> Literal["PASS", "HOLD", "FAIL"]:
    if any(f.severity == "BLOCK" for f in findings):
        return "FAIL"
    return "HOLD" if any(f.severity == "HOLD" for f in findings) else "PASS"


__all__ = ["BRIEF_REQUIRED", "BrandVoice", "CHANNEL_FORMATS", "CHANNEL_FORMAT_NOTE", "ChannelFormat",
           "EditorialFinding", "HYPE_TERMS", "MAX_SENTENCE_WORDS", "PROMISE_TERMS", "brand_voice_from_guidelines",
           "brief_completeness", "check_copy", "verdict"]
