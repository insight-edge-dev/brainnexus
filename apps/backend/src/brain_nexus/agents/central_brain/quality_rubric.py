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


__all__ = ["AVG_SENTENCE_WORDS", "LONG_SENTENCE_WORDS", "SLANG", "Score", "brand_voice", "clarity",
           "personalised_advice", "register_markers"]
