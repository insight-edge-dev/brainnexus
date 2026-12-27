"""Deterministic semantic claim matching for the claims pipeline (Batch 9 lane 2; sandbox, pre-T00).

``semantic_match(claim, evidence)`` compares a claim with one evidence text after normalization, without any model,
network or new dependency:

* **lemmas**: lower-case tokens, a small irregular-verb table and a conservative suffix stemmer (same function on
  both sides, so inflections such as *increased / increases / increase* meet);
* **synonym groups**: direction words (*rose, climbed, increased, hiked* -> ``rise``; *fell, declined, dropped, cut*
  -> ``fall``) and a few fixed abbreviations (*RBI*, *SEBI*, *GDP*, *CPI*) expanded to their full names;
* **numbers with units**: ``5%`` = ``5 per cent`` = ``5 percent`` = ``5 pct``; ``25 bps`` = ``0.25%``; ``Rs 1,000``
  = ``INR 1000`` = ``1 thousand rupees``; ``1.5 lakh``, ``2 crore``, ``3 million``; ``10x`` = ``10 times``; a bare
  four-digit 1900-2100 is a year; month names are typed values. Values compare as exact decimals *with* their unit
  (``6.5%`` != ``6.5 years``; ``March`` != ``April``).

Safety (never weaker than the lexical rule in ``claims_b8b``):

* the semantic overlap threshold (``SEMANTIC_MIN = 0.6``) is above the lexical ``MATCH_MIN = 0.5`` and a semantic
  match needs at least ``MIN_CONCEPTS = 3`` content concepts in the claim;
* every claim quantity must appear in the evidence with the same value **and unit** (the lexical rule only compares
  digit strings, so ``6.5%`` vs ``6.5 years`` passes there and is refused here);
* a **negation mismatch** (one side negated) or a **direction conflict** (rise vs fall) refuses the match, and in the
  pipeline it also overrides a lexical match (``refuses_lexical``) - a tightening the lexical rule cannot make;
* a same-subject direction conflict, negation mismatch or same-unit value conflict is a **contradiction**;
* an embedding space is consulted only when it is registered ``VERIFIED`` and non-synthetic (``memory.spaces``);
  it can only *confirm* a semantic match (cosine >= ``EMBEDDING_MIN``), never create one. No such space exists
  today (real embeddings are disabled), so matching is fully deterministic.

A semantic match is still only a *mapping*: ``SUPPORTED`` keeps ``independently_verified: false`` and the human
approval requirement (ADR-0020/0029/0040, PROPOSED). Thresholds are sandbox defaults, not owner policy.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol

from brain_nexus.core.place_names import other_place, places

SEMANTIC_MIN = 0.6
CONTRADICTION_SUBJECT_MIN = 0.6
EMBEDDING_MIN = 0.8
MIN_CONCEPTS = 3  # a semantic match needs >= 3 content concepts + typed values (figures, months) in the claim
VERSION = "b9.semantic_match.v2"  # v2 (Mission 45): a figure of another place than the source's is no match

_STOP = frozenset("the and for with that this from are was were has have had its it's into your you our can will "
                  "but they them their about than then there what when which who how also more most such very each "
                  "other some any all may might could should would one two per cent percent pct is be been being "
                  "a an of in on at to by as or it".split())
NEGATORS = frozenset({"not", "no", "never", "cannot", "can't", "won't", "isn't", "wasn't", "aren't", "weren't",
                      "didn't", "doesn't", "don't", "hasn't", "haven't", "hadn't", "without", "neither", "nor",
                      "none"})
IRREGULAR = {"rose": "rise", "risen": "rise", "rising": "rise", "rises": "rise", "fell": "fall", "fallen": "fall",
             "falling": "fall", "falls": "fall", "grew": "grow", "grown": "grow", "growing": "grow", "shrank": "shrink",
             "shrunk": "shrink", "cut": "cut", "cuts": "cut", "cutting": "cut", "lost": "lose", "losing": "lose",
             "went": "go", "gone": "go", "paid": "pay", "sold": "sell", "bought": "buy", "held": "hold",
             "kept": "keep", "left": "leave", "made": "make", "set": "set"}
UP_WORDS = ("rise", "increase", "climb", "grow", "jump", "surge", "raise", "hike", "higher", "soar", "accelerate",
            "up", "expand", "advance")
DOWN_WORDS = ("fall", "decrease", "decline", "drop", "dip", "slide", "slip", "cut", "reduce", "lower", "down",
              "shrink", "plunge", "slump")
PHRASES = ((r"\breserve bank of india\b", "rbi"), (r"\bsecurities and exchange board of india\b", "sebi"),
           (r"\bgross domestic product\b", "gdp"), (r"\bconsumer price index\b", "cpi"),
           (r"\bconsumer price inflation\b", "cpi inflation"), (r"\bbasis points?\b", "bps"),
           (r"\bper\s?cent\b", "%"), (r"\bpercent(age)?\b", "%"), (r"\bpct\b", "%"),
           (r"\b(go|went|gone|goes) up\b", "rise"), (r"\b(go|went|gone|goes) down\b", "fall"))
MULTIPLIER = {"thousand": Decimal(1000), "lakh": Decimal(100_000), "lakhs": Decimal(100_000),
              "crore": Decimal(10_000_000), "crores": Decimal(10_000_000), "million": Decimal(1_000_000),
              "mn": Decimal(1_000_000), "billion": Decimal(1_000_000_000), "bn": Decimal(1_000_000_000)}
CURRENCY = {"rs": "INR", "rs.": "INR", "inr": "INR", "₹": "INR", "rupee": "INR", "rupees": "INR", "$": "USD",
            "usd": "USD", "dollar": "USD", "dollars": "USD"}
_QTY = re.compile(
    r"(?P<cur>₹|\$|\brs\.?|\binr\b|\busd\b)?\s*(?P<num>\d+(?:,\d{2,3})*(?:\.\d+)?)\s*"
    r"(?P<mult>thousand|lakhs?|crores?|million|mn|billion|bn)?\s*(?P<unit>%|bps|x\b|times\b|rupees?\b|dollars?\b|"
    r"years?\b|months?\b|days?\b)?", re.IGNORECASE)


_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = re.compile(r"\b(jan(?:uary)?|feb(?:ruary)?|march|apr(?:il)?|may(?=\s+\d)|june|july|aug(?:ust)?|"
                    r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b")


class EmbeddingSimilarity(Protocol):
    """An embedding comparison bound to one registered space (``memory.spaces.EmbeddingSpace``)."""

    space: Any

    def similarity(self, a: str, b: str) -> float: ...


@dataclass(frozen=True)
class Quantity:
    value: Decimal
    unit: str | None

    def __str__(self) -> str:
        return f"{self.value.normalize():f}{'' if self.unit is None else ' ' + self.unit}"


@dataclass(frozen=True)
class SemanticResult:
    score: float
    numbers_match: bool
    negation_mismatch: bool
    direction_conflict: bool
    value_conflict: bool
    unit_conflict: bool
    matches: bool
    contradicts: bool
    refuses_lexical: bool  # a refusal the lexical rule cannot see; the pipeline then rejects a lexical match too
    embedding: str  # NOT_USED (no VERIFIED non-synthetic space) | CONFIRMED | REFUSED
    reasons: tuple[str, ...] = field(default=())
    place_conflict: bool = False  # the figure belongs to another place than the claim names (QA501-Q06-04)

    def as_dict(self) -> dict[str, Any]:
        return {"score": self.score, "numbers_match": self.numbers_match, "negation_mismatch": self.negation_mismatch,
                "direction_conflict": self.direction_conflict, "value_conflict": self.value_conflict,
                "unit_conflict": self.unit_conflict, "place_conflict": self.place_conflict, "matches": self.matches, "contradicts": self.contradicts,
                "refuses_lexical": self.refuses_lexical, "embedding": self.embedding, "reasons": list(self.reasons)}


# ---- normalization --------------------------------------------------------------------------------------------
def lemma(w: str) -> str:
    w = w.lower().strip("'")
    w = IRREGULAR.get(w, w)
    for suf in ("ations", "ation", "ings", "ing", "edly", "ied", "ies", "ed", "es", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            if suf == "s" and w.endswith("ss"):
                break
            if suf in ("ied", "ies"):
                return w[: -len(suf)] + "y"
            w = w[: -len(suf)]
            break
    if len(w) >= 4 and w.endswith("e"):
        w = w[:-1]
    return w


UP = frozenset(lemma(w) for w in UP_WORDS)
DOWN = frozenset(lemma(w) for w in DOWN_WORDS)


def _normalize(s: str) -> str:
    t = s.lower().replace("’", "'")
    for pat, rep in PHRASES:
        t = re.sub(pat, rep, t)
    return t


def quantities(s: str) -> set[Quantity]:
    """Numbers with their unit, after phrase normalization. Exact decimals; bps become percent."""
    out: set[Quantity] = set()
    for m in _QTY.finditer(_normalize(s)):
        try:
            v = Decimal(m.group("num").replace(",", ""))
        except InvalidOperation:  # pragma: no cover - the regex only yields digits
            continue
        mult = (m.group("mult") or "").lower()
        if mult:
            v *= MULTIPLIER[mult]
        unit_raw = (m.group("unit") or "").lower().rstrip("s") if m.group("unit") else ""
        cur = (m.group("cur") or "").lower().strip()
        unit: str | None
        if unit_raw == "bp":
            v, unit = v / Decimal(100), "%"
        elif unit_raw == "%":
            unit = "%"
        elif unit_raw in ("x", "time"):
            unit = "x"
        elif unit_raw in ("rupee", "dollar"):
            unit = CURRENCY[unit_raw]
        elif unit_raw in ("year", "month", "day"):
            unit = unit_raw
        elif cur:
            unit = CURRENCY.get(cur, CURRENCY.get(cur.rstrip("."), None))
        elif not mult and "." not in m.group("num") and 1900 <= v <= 2100 and len(m.group("num")) == 4:
            unit = "calendar_year"
        else:
            unit = None
        if cur and unit not in ("INR", "USD"):
            unit = CURRENCY.get(cur, CURRENCY.get(cur.rstrip("."), unit))
        out.add(Quantity(v.normalize(), unit))
    for m in _MONTH.finditer(_normalize(s)):  # month names are typed values too ("March" != "April")
        out.add(Quantity(Decimal(_MONTHS.index(m.group(1)[:3]) + 1), "calendar_month"))
    return out


def concepts(s: str) -> tuple[set[str], bool, set[str]]:
    """(content lemmas, negated, directions) of one text."""
    t = _normalize(s)
    toks = re.findall(r"[a-z][a-z0-9']*", t)
    negated = any(x in NEGATORS or x.endswith("n't") for x in toks)
    lem = {lemma(x) for x in toks if x not in _STOP and x not in NEGATORS and len(x) >= 2}
    dirs = {"up" for x in lem if x in UP} | {"down" for x in lem if x in DOWN}
    canon = {("rise" if x in UP else "fall" if x in DOWN else x) for x in lem}
    canon -= {"january", "february", "march", "april", "june", "july", "august", "september", "october",
              "november", "december"}
    canon -= {"rs", "inr", "usd", "rupee", "dollar", "x", "time", "bps", "year", "month", "day", "lakh", "crore",
              "thousand", "million", "billion", "mn", "bn"}
    return canon, negated, dirs


def usable_space(embed: EmbeddingSimilarity | None) -> bool:
    sp = getattr(embed, "space", None) if embed is not None else None
    return sp is not None and getattr(sp, "status", None) == "VERIFIED" and getattr(sp, "synthetic", True) is False


# ---- matching -------------------------------------------------------------------------------------------------
def _sentences(s: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"(?<=[.!?;])\s+|\n+", s) if p.strip()]
    return parts or [s]


_CLAUSE = re.compile(r",\s+|;\s+|:\s+|\s+(?:but|whereas|while|although|though)\s+|\s+[-\u2013\u2014]\s+", re.IGNORECASE)


def _scoped_negation(claim_concepts: set[str], evidence: str, sentence_negated: bool) -> bool:
    """Negation of the evidence clauses that share a concept with the claim (the whole sentence when none does)."""
    if not sentence_negated:
        return False
    overlapping = [neg for w, neg, _ in (concepts(c) for c in _CLAUSE.split(evidence) if c.strip()) if w & claim_concepts]
    return any(overlapping) if overlapping else sentence_negated


def _place_conflict(claim: str, sentence: str, evidence: str) -> str | None:
    """Why the figure of this sentence belongs to another place. A sentence that names no place has the one of its whole text."""
    if all(q.unit in ("calendar_year", "calendar_month") for q in quantities(claim)):
        return None
    other = other_place(claim, [sentence if places(sentence) else evidence])
    return f"the figure is for {', '.join(other[1])}, the claim names {', '.join(other[0])}" if other else None


def _single(claim: str, evidence: str, embed: EmbeddingSimilarity | None, similarity_floor: float, whole: str) -> SemanticResult:
    cw, cneg, cdir = concepts(claim)
    ew, eneg, edir = concepts(evidence)
    cq, eq = quantities(claim), quantities(evidence)
    total = len(cw) + len(cq)  # content concepts and typed values (figures, months) both carry the claim's subject
    score = round((len(cw & ew) + len(cq & eq)) / total, 3) if cw else 0.0
    numbers_match = cq <= eq
    e_units = {q.unit for q in eq}
    value_conflict = any(q not in eq and q.unit is not None and q.unit in e_units for q in cq)
    unit_conflict = any(q not in eq and any(x.value == q.value and x.unit != q.unit for x in eq) for q in cq)
    # Home integration (2026-12-21): the evidence sentence's negation is read only from its clauses that share a
    # concept with the claim, so an unrelated negated clause ("..., not from how confident you feel") does not make a
    # claim about another clause of the same sentence a negation mismatch. Any overlapping negated clause still counts
    # ("Returns, however, are not guaranteed" stays negated for a claim about guaranteed returns).
    negation_mismatch = cneg != _scoped_negation(cw, evidence, eneg)
    # Mission 43: the same reading on the claim's side, for a contradiction only. "Position size follows from your stop,
    # not from how confident you feel" does not deny another approved sentence about position size. A match and the
    # refusal of a lexical match still use the strict reading above: an unrelated denial never becomes support.
    denies = _scoped_negation(ew, claim, cneg) != _scoped_negation(cw, evidence, eneg)
    direction_conflict = bool(cdir and edir and cdir.isdisjoint(edir))
    place = _place_conflict(claim, evidence, whole)
    reasons: list[str] = [place] if place else []
    if negation_mismatch:
        reasons.append("negation mismatch (one side is negated)")
    if direction_conflict:
        reasons.append(f"direction conflict ({'/'.join(sorted(cdir))} vs {'/'.join(sorted(edir))})")
    if unit_conflict:
        reasons.append("same value with a different unit")
    if value_conflict:
        reasons.append("same unit with a different value")
    if not numbers_match and not (unit_conflict or value_conflict):
        reasons.append("claim figure absent from the evidence")
    ok = (score >= SEMANTIC_MIN and total >= MIN_CONCEPTS and numbers_match and not negation_mismatch
          and not direction_conflict and not place)
    embedding = "NOT_USED"
    if ok and usable_space(embed):
        try:
            sim = float(embed.similarity(claim, evidence))  # type: ignore[union-attr]
        except Exception:  # noqa: BLE001  fail closed: an unusable comparison confirms nothing
            sim = -1.0
        embedding = "CONFIRMED" if sim >= similarity_floor else "REFUSED"
        if embedding == "REFUSED":
            ok = False
            reasons.append("embedding similarity below the floor (verified space)")
    contradicts = score >= CONTRADICTION_SUBJECT_MIN and (direction_conflict or denies or value_conflict)
    return SemanticResult(score=score, numbers_match=numbers_match, negation_mismatch=negation_mismatch,
                          direction_conflict=direction_conflict, value_conflict=value_conflict,
                          unit_conflict=unit_conflict, matches=ok, contradicts=contradicts,
                          refuses_lexical=bool(place) or score >= SEMANTIC_MIN and (negation_mismatch or direction_conflict
                                                                                    or unit_conflict),
                          embedding=embedding, reasons=tuple(reasons), place_conflict=bool(place))


def semantic_match(claim: str, evidence: str, embed: EmbeddingSimilarity | None = None,
                   similarity_floor: float = EMBEDDING_MIN) -> SemanticResult:
    """Claim vs the evidence, sentence by sentence (a negation elsewhere in the evidence does not affect an unrelated
    sentence). A matching sentence wins (highest score); otherwise a contradicting one; otherwise the best score."""
    results = [_single(claim, s, embed, similarity_floor, evidence) for s in _sentences(evidence)[:40]]
    matching = [r for r in results if r.matches]
    if matching:
        return max(matching, key=lambda r: r.score)
    contra = [r for r in results if r.contradicts]
    if contra:
        return max(contra, key=lambda r: r.score)
    return max(results, key=lambda r: (r.score, r.refuses_lexical))


def combine(lexical_ok: bool, lexical_contra: bool, sem: SemanticResult) -> tuple[str, str]:
    """(relation, method) for one claim/evidence pair. Contradiction from either rule wins; a semantic refusal the
    lexical rule cannot see rejects a lexical match; otherwise either rule may map."""
    if lexical_contra or sem.contradicts:
        return "contradicts", ("lexical" if lexical_contra else "semantic")
    if lexical_ok and sem.refuses_lexical:
        return "weak", "semantic_refusal"
    if lexical_ok and sem.matches:
        return "matches", "lexical+semantic"
    if lexical_ok:
        return "matches", "lexical"
    if sem.matches:
        return "matches", "semantic"
    return "weak", "none"


Matcher = Callable[[str, str], SemanticResult]

__all__ = ["CONTRADICTION_SUBJECT_MIN", "EMBEDDING_MIN", "EmbeddingSimilarity", "Matcher", "Quantity",
           "SEMANTIC_MIN", "SemanticResult", "VERSION", "combine", "concepts", "lemma", "quantities",
           "semantic_match", "usable_space"]
