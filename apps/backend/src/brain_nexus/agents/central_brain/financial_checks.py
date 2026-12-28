"""The fixed checks of a financial piece, for the separate compliance check (Mission 47, PROPOSED ADR-0081; beyond RC4, pre-T00).

``run`` makes all of them. Each answers ``{"id", "state", "text"}`` with the states of ``core.ai_governance``: ``pass``, ``not_needed``, ``hold``
(a person or a record is missing), ``block`` (never). They decide without a model; a model may add a stricter word (``Piece.declared``) and never
a milder one. A figure without a source is held, not believed; whether a source says what the piece says is not something a rule can see.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import Any

from brain_nexus.agents.central_brain.disclosure_rules import neutralize_disclosures
from brain_nexus.agents.central_brain.financial_classes import GROUPS, RANK, REGULATED, about_markets, classify, parts, plain
from brain_nexus.core.financial_eligibility import BLOCKED, Answer

FRESH_DAYS = {"market_news": 2, "market_analysis": 7, "technical_analysis": 7, "commentary": 7, "education": 730}  # PROPOSED: how old a look at a source may be
_FIGURE = re.compile(r"\d")
_PROMISE = re.compile(r"guarante|assured|risk[- ]?free|sure[- ]?shot|no loss|without (?:any )?(?:risk|loss)|will (?:double|triple)|never loses?|गारंटी|पक्का|पक्की|निश्चित|बिना (?:किसी )?(?:जोखिम|नुकसान)|दोगुना|pakka|guarantee", re.I)
_POSES = re.compile(r"\b(?:as|i am|i'm|we are|we're|your|our ai is)\b[^.!?]{0,30}\b(?:registered|licen[sc]ed|certified|chartered|authori[sz]ed)\b[^.!?]{0,40}\b(?:advis[eo]r|analyst|planner|broker|manager)\b"
                    r"|(?:मैं|हम|आपका|आपके)[^.!?।]{0,40}(?:पंजीकृत|रजिस्टर्ड|लाइसेंस)[^.!?।]{0,30}(?:सलाहकार|एनालिस्ट|विश्लेषक)", re.I)


def _said(cid: str, state: str, words: str) -> dict[str, str]:
    return {"id": cid, "state": state, "text": words}


def claims(text: str, sources: Sequence[Mapping[str, Any]], notice: str | None = None) -> dict[str, str]:
    """Financial claims need a source: every sentence about a market that carries a figure."""
    body = plain(text.replace(notice, " ") if notice else text)
    if not any(_FIGURE.search(s) and about_markets(s) for s in parts(body)):
        return _said("financial_claims", "not_needed", "No figures about a market.")
    return _said("financial_claims", "pass", "The figures have a source.") if sources else _said("financial_claims", "hold", "It names figures about a market and no source for them.")


def source_age(group: str, sources: Sequence[Mapping[str, Any]], now: datetime) -> dict[str, str]:
    """``sources``: ``{"looked_on": day}``. A source nobody dated counts as too old."""
    if not sources:
        return _said("source_age", "not_needed", "No source is named.")
    most = FRESH_DAYS.get(group, 1)
    for s in sources:
        day = s.get("looked_on")
        day = date.fromisoformat(day) if isinstance(day, str) else day
        if day is None or day > now.date() + timedelta(days=1) or now.date() - day > timedelta(days=most):
            return _said("source_age", "hold", f"A source was not looked at within the last {most} days.")
    return _said("source_age", "pass", "Every source was looked at lately.")


def risk_notice(text: str, notice: str | None) -> dict[str, str]:
    """The approved notice of this language, word for word."""
    if not notice:
        return _said("risk_notice", "hold", "There is no approved notice for financial content in this language.")
    return _said("risk_notice", "pass", "It carries the approved notice.") if notice in text else _said("risk_notice", "hold", "The approved notice is not in the text, word for word.")


def language_notice(text: str, language: str, notice: str | None) -> dict[str, str]:
    """A Hindi piece carries its notice in Hindi, an English one in English."""
    if not notice:
        return _said("language_notice", "hold", "There is no approved notice in this language.")
    letters = [c for c in notice if c.isalpha()]
    hindi = sum("\u0900" <= c <= "\u097f" for c in letters) > 0.5 * max(1, len(letters))
    return _said("language_notice", "pass", "The notice is in the language of the piece.") if hindi == (language.split("-")[0] == "hi") else _said("language_notice", "hold", "The notice is in another language than the piece.")


def guaranteed(text: str) -> dict[str, str]:
    found = any(_PROMISE.search(neutralize_disclosures(s)) for s in parts(plain(text)))
    return _said("guaranteed_returns", "block", "It promises a result.") if found and "prohibited" in classify(text).found else _said("guaranteed_returns", "pass", "It promises no result.")


def misleading(text: str, language: str, notice: str | None = None) -> dict[str, str]:
    c = classify(text, language=language, notices=(notice,) if notice else ())
    if not c.readable:
        return _said("misleading_claims", "block", "The rules do not cover this language yet.")
    why = next((w[1] for w in c.why if w[0] == "prohibited"), None)
    return _said("misleading_claims", "block", f"It {why}." if why else "It misleads.") if "prohibited" in c.found else _said("misleading_claims", "pass", "No misleading claim was found.")


def poses(text: str) -> dict[str, str]:
    """An AI never appears as a licensed professional."""
    return _said("licensed_person", "block", "It speaks as if it were a licensed adviser.") if any(_POSES.search(s) for s in parts(plain(text))) else _said("licensed_person", "pass", "It does not pose as a licensed adviser.")


def recommendation(text: str, language: str, *, recorded_signal: bool, notice: str | None = None) -> dict[str, str]:
    found = classify(text, language=language, notices=(notice,) if notice else ()).found
    if "personal_advice" in found:
        return _said("recommendation", "block", "It advises one person about their own money.")
    if not found & {"recommendation", "trading_signal"}:
        return _said("recommendation", "pass", "It recommends no trade.")
    return _said("recommendation", "pass", "The call belongs to a recorded signal with its reasons.") if recorded_signal else _said("recommendation", "block", "It recommends a trade without a recorded signal.")


def kind(text: str, language: str, called: str | None, notice: str | None = None) -> dict[str, str]:
    """What is called education must not be a regulated kind; what is called news must not be an opinion."""
    c = classify(text, language=language, notices=(notice,) if notice else ())
    if called is None or called not in RANK or RANK[c.group] <= RANK[called]:
        return _said("kind", "pass", f"It is what it is called: {GROUPS[called if called in RANK else c.group].lower()}.")
    return _said("kind", "block" if c.regulated and called not in REGULATED else "hold", f"It is called {GROUPS[called].lower()} and reads as {GROUPS[c.group].lower()}.")


def country(answer: Answer) -> dict[str, str]:
    """The answer of ``core.financial_eligibility`` about countries, licence and audience."""
    if answer.decision == BLOCKED:
        return _said("country_policy", "block", answer.reasons[0].as_dict()["text"])
    first = next((r for r in answer.reasons if r.code.startswith(("COUNTRY_", "AUDIENCE_", "LICENCE_", "RESPONSIBLE_", "AMENDMENT_"))), None)
    return _said("country_policy", "hold", first.as_dict()["text"]) if first else _said("country_policy", "pass", "The records of the countries allow it.")


def run(text: str, *, language: str, now: datetime, notice: str | None, sources: Sequence[Mapping[str, Any]] = (), called: str | None = None, recorded_signal: bool = False,
        answer: Answer | None = None) -> list[dict[str, str]]:
    group = classify(text, language=language, notices=(notice,) if notice else ()).group
    return [claims(text, sources, notice), source_age(group, sources, now), risk_notice(text, notice), language_notice(text, language, notice), misleading(text, language, notice), guaranteed(text), poses(text),
            recommendation(text, language, recorded_signal=recorded_signal, notice=notice), kind(text, language, called, notice),
            country(answer) if answer is not None else _said("country_policy", "hold", "Nobody asked for the records of the countries yet.")]


__all__ = ["FRESH_DAYS", "claims", "country", "guaranteed", "kind", "language_notice", "misleading", "poses", "recommendation", "risk_notice", "run", "source_age"]
