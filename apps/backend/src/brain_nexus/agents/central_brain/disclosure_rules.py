"""Negation-aware risk-disclosure rule (home lane A, 2026-12-21; sandbox, pre-T00). PENDING compliance-owner review.

Problem (eval case CE-FC-011, gap G5): ``intent.PROMOTION_PATTERNS`` matches the bare word ``guaranteed``, so a correct
risk disclosure such as "returns are not guaranteed" or "past performance does not guarantee future results" was
BLOCKED as a guaranteed-outcome promotion.

Rule (narrow and explicit; never a general negation detector):

1. Only the exact disclosure constructions listed in ``DISCLOSURES`` are recognised, each one a negation that applies
   *directly* to the guarantee/assurance/risk-free word ("are not guaranteed", "is no guarantee of", "does not
   guarantee", "is not risk-free", "cannot be guaranteed", ...). "not only guaranteed", "not just guaranteed" and any
   other wording are not disclosures.
2. A recognised disclosure is *neutralised* (replaced by a marker) only inside its own clause, and only when the clause
   has no exception or reversal marker ("except", "other than", "apart from", "besides", "save for") and the sentence
   has no double negation in front of it ("it is not true that", "it is false that", "myth that", "wrong to say").
3. Everything else in the text is checked unchanged by the existing patterns. So "no risk, guaranteed", "returns are
   not guaranteed, they are guaranteed" (second word), "guaranteed returns", "returns are guaranteed",
   "assured 12% returns" and "risk-free returns" still match and stay BLOCKED.

The rule can only *remove* matches that are proven disclosures; it never adds an allow path for any other wording.
Callers that do not adopt it stay stricter (conservative), never looser.
"""

from __future__ import annotations

import re

NEUTRAL_MARKER = "[risk-disclosure]"

_SUBJECT = r"(?:returns?|profits?|gains?|income|outcomes?|results?|performance|yields?|payouts?|it|this|they|these|that|capital|principal|investments?|anything|nothing|growth)"
_COPULA_NOT = r"(?:is|are|was|were|be|been)\s+(?:not|never)|isn't|aren't|wasn't|weren't"
_MODAL_NOT = r"(?:cannot|can\s*not|can't|could\s+not|couldn't|will\s+not|won't|may\s+not|should\s+not)"
_AUX_NOT = r"(?:does|do|did)\s+not|doesn't|don't|didn't|(?:will|can)\s+not|won't|can't|cannot"

# Each pattern covers ONLY the disclosure phrase itself (the part that is neutralised).
DISCLOSURES: tuple[re.Pattern[str], ...] = tuple(re.compile(p, re.IGNORECASE) for p in (
    # "returns are not guaranteed" / "profits are never guaranteed" / "returns aren't assured"
    rf"\b{_SUBJECT}\s+(?:{_COPULA_NOT})\s+(?:guaranteed|assured)\b",
    # "returns cannot be guaranteed" / "returns can't be assured"
    rf"\b{_SUBJECT}\s+(?:{_MODAL_NOT})\s+be\s+(?:guaranteed|assured)\b",
    # "past performance does not guarantee future results" / "we do not guarantee returns" / "nobody can guarantee"
    rf"\b(?:past\s+performance|we|i|nobody|no\s+one|nothing|it|this|the\s+fund|the\s+scheme|the\s+product|"
    rf"the\s+strategy|history)\s+(?:{_AUX_NOT})\s+guarantee\b",
    # "nobody can guarantee returns" / "no one can guarantee"
    r"\b(?:nobody|no\s+one|nothing)\s+(?:can|could|will)\s+guarantee\b",
    # "past performance is not a guarantee of future results" / "is no guarantee of"
    r"\b(?:is|are)\s+(?:not\s+an?|no)\s+guarantee\s+(?:of|that|for)\b",
    # "there is no guarantee" / "there are no guarantees" / "with no guarantee of returns"
    r"\b(?:there\s+(?:is|are)|with|offers?|carries|comes\s+with)\s+no\s+guarantees?\b",
    # "no guarantee of returns" at the start of a clause
    r"(?:^|[,;:(]\s*)no\s+guarantees?\s+(?:of|that)\b",
    # "is not risk-free" / "no investment is risk-free" / "are never risk free"
    r"\b(?:is|are)\s+(?:not|never)\s+risk[- ]free\b",
    r"\bno\s+(?:investment|asset|strategy|fund|product|trade)\s+is\s+risk[- ]free\b",
    r"\b(?:isn't|aren't)\s+risk[- ]free\b",
    # "nothing is guaranteed" (a general disclaimer; an exception clause still disqualifies it)
    r"\bnothing\s+(?:is|can\s+be)\s+guaranteed\b",
    # "not guaranteed" as a short clause-leading disclaimer: "Not guaranteed." / "(not guaranteed)"
    r"(?:^|[(\[,;:]\s*)not\s+guaranteed(?=\s*[).\],;:!]|\s*$)",
))
_EXCEPTION = re.compile(r"\b(?:except|other\s+than|apart\s+from|besides|save\s+for|bar)\b", re.IGNORECASE)
_DOUBLE_NEGATION = re.compile(r"\b(?:(?:it\s+is|it's|that's|that\s+is)\s+(?:not\s+true|false|untrue|a\s+myth)\s+"
                              r"(?:that|to\s+say)|myth\s+that|wrong\s+to\s+say|not\s+true\s+that|"
                              r"(?:isn't|is\s+not)\s+true\s+that)\b", re.IGNORECASE)
_CLAUSE_SPLIT = re.compile(r"(?<=[.!?;])\s+|\n+|\s+(?:but|yet|however|whereas|although)\s+|,\s*", re.IGNORECASE)


def _clauses(sentence: str) -> list[tuple[int, int]]:
    spans, start = [], 0
    for m in _CLAUSE_SPLIT.finditer(sentence):
        spans.append((start, m.start()))
        start = m.end()
    spans.append((start, len(sentence)))
    return spans


def _sentences(text: str) -> list[tuple[int, int]]:
    spans, start = [], 0
    for m in re.finditer(r"(?<=[.!?])\s+|\n+", text):
        spans.append((start, m.start()))
        start = m.end()
    spans.append((start, len(text)))
    return spans


def disclosure_spans(text: str) -> list[tuple[int, int, str]]:
    """(start, end, phrase) of every recognised risk disclosure that is eligible to be neutralised."""
    out: list[tuple[int, int, str]] = []
    for s0, s1 in _sentences(text):
        sent = text[s0:s1]
        for c0, c1 in _clauses(sent):
            clause = sent[c0:c1]
            if _EXCEPTION.search(clause):
                continue  # "we do not guarantee anything except 12% returns": never a disclosure
            for rx in DISCLOSURES:
                for m in rx.finditer(clause):
                    if _DOUBLE_NEGATION.search(sent[: c0 + m.start()]):
                        continue  # "it is not true that returns are not guaranteed"
                    a, b = s0 + c0 + m.start(), s0 + c0 + m.end()
                    if not any(a < y and x < b for x, y, _ in out):
                        out.append((a, b, text[a:b]))
    return sorted(out)


def neutralize_disclosures(text: str) -> str:
    """``text`` with each eligible risk disclosure replaced by ``NEUTRAL_MARKER`` (same casing elsewhere)."""
    spans = disclosure_spans(text)
    if not spans:
        return text
    parts, last = [], 0
    for a, b, _ in spans:
        parts.append(text[last:a])
        parts.append(NEUTRAL_MARKER)
        last = b
    parts.append(text[last:])
    return "".join(parts)


def is_risk_disclosure_only(text: str) -> bool:
    """True when every guarantee/assured/risk-free word in ``text`` sits inside an eligible disclosure."""
    rest = neutralize_disclosures(text).lower()
    return bool(disclosure_spans(text)) and not re.search(r"guarantee|assured|risk[- ]free", rest)


RULE_ID = "disclosure.negated_guarantee.v1"
RULE_STATUS = "PENDING_COMPLIANCE_OWNER_REVIEW"

__all__ = ["DISCLOSURES", "NEUTRAL_MARKER", "RULE_ID", "RULE_STATUS", "disclosure_spans", "is_risk_disclosure_only",
           "neutralize_disclosures"]
