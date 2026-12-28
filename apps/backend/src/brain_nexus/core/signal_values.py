"""A trading signal as values: what belongs into it, what cannot be right, the exact ratio, and its words (Mission 47, PROPOSED ADR-0081).

Pure functions. Prices are decimal numbers in text form; a floating number is refused. The ratio of gain to risk is computed here, never
taken from anybody: from the worst entry of the range, rounded down. The words that go out are written by ``render`` from the values. The
three free texts (analysis, what ends the idea, uncertainty) may explain the values and may not say anything else than they do.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from fractions import Fraction
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from brain_nexus.agents.central_brain.financial_classes import classify, plain
from brain_nexus.core.finance_records import AssetClass, OfficialSource
from brain_nexus.core.market_data import AHEAD_S, FRESH_S, Ask, Quote

MAX_LIFE = timedelta(days=30)  # PROPOSED
Price = Annotated[str, Field(pattern=r"^\d{1,12}(\.\d{1,10})?$", description="as text, with a point: 2400.50")]
Timeframe = Literal["5m", "15m", "1h", "4h", "1d", "1w"]
FRAMES = {"en": {"5m": "5 minutes", "15m": "15 minutes", "1h": "1 hour", "4h": "4 hours", "1d": "1 day", "1w": "1 week"},
          "hi": {"5m": "5 मिनट", "15m": "15 मिनट", "1h": "1 घंटा", "4h": "4 घंटे", "1d": "1 दिन", "1w": "1 सप्ताह"}}


class SignalTexts(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    analysis: str = Field(min_length=20, max_length=3000)
    invalidation: str = Field(min_length=10, max_length=600, description="what ends the idea")
    uncertainty: str = Field(min_length=10, max_length=600, description="what is not known, and why the confidence is what it is")


class SignalIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    instrument: str = Field(min_length=1, max_length=60, pattern=r"^[A-Za-z0-9][A-Za-z0-9 ./&_-]*$")
    asset_class: AssetClass
    market: str = Field(min_length=1, max_length=80)
    exchange: str = Field(min_length=1, max_length=80)
    currency: str = Field(pattern=r"^[A-Z]{3,5}$")
    direction: Literal["long", "short"]
    analysis_at: AwareDatetime
    market_data_at: AwareDatetime
    timeframe: Timeframe
    entry_low: Price
    entry_high: Price
    stop_loss: Price
    targets: list[Price] = Field(min_length=1, max_length=5)
    texts: dict[Literal["en", "hi"], SignalTexts] = Field(min_length=1)
    sources: list[OfficialSource] = Field(min_length=1, max_length=10)
    confidence: Literal["low", "medium", "high"]
    expires_at: AwareDatetime
    countries: list[Annotated[str, Field(pattern=r"^[A-Z]{2}$")]] = Field(min_length=1, max_length=60)
    platform: str = Field(min_length=1, max_length=40, pattern=r"^[a-z_]+$")
    responsible: str | None = Field(default=None, min_length=3, max_length=300, description="the licensed person or company that answers for it")
    origin: Literal["person", "ai"]


SENTENCE = {
    "SIGNAL_PRICE_ZERO": "A price is above zero.",
    "SIGNAL_ENTRY_RANGE": "The lower entry price is not above the higher one.",
    "SIGNAL_STOP_SIDE": "The stop is on the wrong side: below the entry for a buy, above it for a sell.",
    "SIGNAL_TARGET_SIDE": "A target is on the wrong side: above the entry for a buy, below it for a sell.",
    "SIGNAL_TARGET_ORDER": "The targets go from the nearest to the farthest, each one once.",
    "SIGNAL_TIME_ORDER": "The market price is older than the analysis, and the analysis is older than the end.",
    "SIGNAL_TIME_AHEAD": "The analysis or its market price lies in the future.",
    "SIGNAL_ANALYSIS_ON_OLD_DATA": "The analysis was made on a market price that was too old for this kind of instrument.",
    "SIGNAL_ENDED": "The time of this signal is over.",
    "SIGNAL_TOO_LONG": "A signal ends within 30 days of its analysis.",
    "SIGNAL_TEXT_OTHER_DIRECTION": "The text speaks of the other direction than the signal.",
    "SIGNAL_TEXT_OTHER_PRICE": "The text names a price that is not the entry, the stop or a target of the signal.",
    "SIGNAL_TEXT_OTHER_RATIO": "The text states a ratio. The ratio is computed and stands in the signal itself.",
    "SIGNAL_TEXT_NOT_ALLOWED": "The text promises a result, claims past results, advertises, or advises one person.",
    "SIGNAL_TEXT_LANGUAGE": "The text is not written in the language it is meant for.",
    "SIGNAL_PRICE_PAST_STOP": "The market price has already passed the stop.",
    "SIGNAL_PRICE_PAST_TARGET": "The market price has already reached the first target."}


def ask_of(v: Mapping[str, Any]) -> Ask:
    return Ask(v["instrument"], v["asset_class"], v["exchange"], v["currency"])


def _d(v: Mapping[str, Any], k: str) -> Decimal:
    return Decimal(str(v[k]))


def ratios(v: Mapping[str, Any]) -> list[str]:
    """Gain to risk for each target: 2.50 means 2.50 to win for 1 at risk. Exact fractions, the worst entry of the range, rounded down.
    Only for values without a problem: with the stop at the entry there is no risk to divide by."""
    long = v["direction"] == "long"
    entry, stop = Fraction(_d(v, "entry_high" if long else "entry_low")), Fraction(_d(v, "stop_loss"))
    out = []
    for t in v["targets"]:
        cents = int((Fraction(Decimal(str(t))) - entry) / (entry - stop) * 100)
        out.append(f"{cents // 100}.{cents % 100:02d}")
    return out


def value_problems(v: Mapping[str, Any], now: datetime, fresh_s: Mapping[str, int] = FRESH_S) -> list[str]:
    """What cannot be right in the numbers and times."""
    low, high, stop, targets = _d(v, "entry_low"), _d(v, "entry_high"), _d(v, "stop_loss"), [Decimal(str(t)) for t in v["targets"]]
    long, out = v["direction"] == "long", []
    if min(low, high, stop, *targets) <= 0:
        out.append("SIGNAL_PRICE_ZERO")
    if low > high:
        out.append("SIGNAL_ENTRY_RANGE")
    if not (stop < low if long else stop > high):
        out.append("SIGNAL_STOP_SIDE")
    if any(not (t > high if long else t < low) for t in targets):
        out.append("SIGNAL_TARGET_SIDE")
    if any(not (b > a if long else b < a) for a, b in zip(targets, targets[1:], strict=False)):
        out.append("SIGNAL_TARGET_ORDER")
    made, seen, end = v["analysis_at"], v["market_data_at"], v["expires_at"]
    if not seen <= made < end:
        out.append("SIGNAL_TIME_ORDER")
    if made > now + timedelta(seconds=AHEAD_S):
        out.append("SIGNAL_TIME_AHEAD")
    if made - seen > timedelta(seconds=fresh_s.get(v["asset_class"], 0)):
        out.append("SIGNAL_ANALYSIS_ON_OLD_DATA")
    if end <= now:
        out.append("SIGNAL_ENDED")
    if end - made > MAX_LIFE:
        out.append("SIGNAL_TOO_LONG")
    return out


def price_problems(v: Mapping[str, Any], q: Quote | None) -> list[str]:
    """The idea is over before it went out: the market is already beyond the stop or at the first target."""
    if q is None:
        return []
    stop, first = _d(v, "stop_loss"), Decimal(str(v["targets"][0]))
    if v["direction"] == "long":
        return ["SIGNAL_PRICE_PAST_STOP"] if q.price <= stop else ["SIGNAL_PRICE_PAST_TARGET"] if q.price >= first else []
    return ["SIGNAL_PRICE_PAST_STOP"] if q.price >= stop else ["SIGNAL_PRICE_PAST_TARGET"] if q.price <= first else []


# ---- the free texts ---------------------------------------------------------------------------------------------------------------------
_SELL = re.compile(r"\b(?:sell(?:ing)?(?![- ]?off)|short(?:ing)?(?![- ]?term)|bearish|bech\w*|mandi)\b|बेच|शॉर्ट|मंदी", re.I)
_BUY = re.compile(r"\b(?:buy(?:ing)?|long(?![- ]?term| time| ago)|bullish|khar[ie]+d\w*|tez[ie]+)\b|खरीद|ख़रीद|लॉन्ग|लांग|तेजी|तेज़ी", re.I)
_RATIO = re.compile(r"\b1\s*:\s*\d|\b\d[\d.]*\s*(?::|to)\s*1\b|\b(?:risk|reward)\b[^.!?।]{0,25}\d|(?:जोखिम|रिस्क|रिवॉर्ड)[^.!?।]{0,25}\d", re.I)
_NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?![\w%]|\s?(?:%|percent|per cent|प्रतिशत|फीसदी|मिनट|घंट|दिन|सप्ताह|साल|hours?|minutes?|days?|weeks?|months?|years?|periods?|EMA|SMA))", re.I)
_NAMED = {"stop": re.compile(r"\b(?:stop(?:[- ]?loss)?|sl)\b[^\d.!?।]{0,20}$|(?:स्टॉप(?: ?लॉस)?|स्टॉपलॉस)[^\d.!?।]{0,20}$", re.I),
          "target": re.compile(r"\b(?:targets?|tp\d?|take profit)\b[^\d.!?।]{0,20}$|(?:टारगेट|लक्ष्य)[^\d.!?।]{0,20}$", re.I),
          "entry": re.compile(r"\b(?:entry|enter|entries)\b[^\d.!?।]{0,20}$|(?:एंट्री|प्रवेश)[^\d.!?।]{0,20}$", re.I)}


def text_problems(v: Mapping[str, Any]) -> list[str]:
    """What the free texts say against the values, in every language. A doubt is a problem."""
    out: list[str] = []
    low, high, stop = _d(v, "entry_low"), _d(v, "entry_high"), _d(v, "stop_loss")
    targets = {Decimal(str(t)) for t in v["targets"]}
    fits = {"stop": {stop}, "target": targets, "entry": {low, high}}
    for code, t in v["texts"].items():
        said = plain("\n".join((t["analysis"], t["invalidation"], t["uncertainty"])))
        letters = [c for c in said if c.isalpha()]
        deva = sum("\u0900" <= c <= "\u097f" for c in letters) / max(1, len(letters))
        c = classify(said, language=code)
        if not c.readable or (deva < 0.5 if code == "hi" else deva > 0.1):
            out.append("SIGNAL_TEXT_LANGUAGE")
        if c.readable and c.found & {"prohibited", "personal_advice", "promotion"}:
            out.append("SIGNAL_TEXT_NOT_ALLOWED")
        if (_SELL if v["direction"] == "long" else _BUY).search(said):
            out.append("SIGNAL_TEXT_OTHER_DIRECTION")
        if _RATIO.search(said):
            out.append("SIGNAL_TEXT_OTHER_RATIO")
        for m in _NUMBER.finditer(said):
            n = Decimal(m[0].replace(",", ""))
            named = next((k for k, p in _NAMED.items() if p.search(said[: m.start()])), None)
            if (n not in fits[named]) if named else (low / 2 <= n <= high * 2 and n not in {low, high, stop, *targets}):
                out.append("SIGNAL_TEXT_OTHER_PRICE")
                break
    return list(dict.fromkeys(out))


# ---- the words that go out ---------------------------------------------------------------------------------------------------------------
_WORDS = {
    "en": {"head": "Trading signal", "long": "Buy", "short": "Sell", "market": "Market", "entry": "Entry", "to": "to", "stop": "Stop", "target": "Target", "ratio": "gain to risk",
           "frame": "Time frame", "conf": "Confidence", "low": "low", "medium": "medium", "high": "high", "why": "Analysis", "ends_if": "What ends this idea", "unsure": "What is uncertain",
           "made": "Analysis of", "price": "Market price of", "until": "Valid until", "sources": "Sources", "who": "Responsible", "ai": "Prepared with artificial intelligence, which is no licensed adviser."},
    "hi": {"head": "ट्रेडिंग सिग्नल", "long": "खरीद", "short": "बिक्री", "market": "बाज़ार", "entry": "एंट्री", "to": "से", "stop": "स्टॉप", "target": "टारगेट", "ratio": "जोखिम के मुकाबले लाभ",
           "frame": "समय सीमा", "conf": "भरोसा", "low": "कम", "medium": "मध्यम", "high": "अधिक", "why": "विश्लेषण", "ends_if": "यह विचार कब समाप्त होता है", "unsure": "क्या अनिश्चित है",
           "made": "विश्लेषण का समय", "price": "बाज़ार भाव का समय", "until": "मान्य है", "sources": "स्रोत", "who": "ज़िम्मेदार", "ai": "आर्टिफ़िशियल इंटेलिजेंस की मदद से तैयार, जो लाइसेंस वाला सलाहकार नहीं है।"}}


def _at(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def render(v: Mapping[str, Any], language: str, notice: str | None, attribution: str | None = None) -> str:
    """The whole piece from the values, the same words every time. Nobody edits it afterwards: another text has another fingerprint."""
    w, t = _WORDS[language], v["texts"][language]
    entry = str(v["entry_low"]) if _d(v, "entry_low") == _d(v, "entry_high") else f"{v['entry_low']} {w['to']} {v['entry_high']}"
    lines = [f"{w['head']}: {v['instrument']}, {w[v['direction']]}", f"{w['market']}: {v['market']}, {v['exchange']}, {v['currency']}", f"{w['entry']}: {entry}", f"{w['stop']}: {v['stop_loss']}",
             *(f"{w['target']} {n}: {x} ({w['ratio']} {r})" for n, (x, r) in enumerate(zip(v["targets"], ratios(v), strict=True), 1)),
             f"{w['frame']}: {FRAMES[language][v['timeframe']]}", f"{w['conf']}: {w[v['confidence']]}", "", f"{w['why']}: {t['analysis']}", f"{w['ends_if']}: {t['invalidation']}", f"{w['unsure']}: {t['uncertainty']}", "",
             f"{w['made']}: {_at(v['analysis_at'])}", f"{w['price']}: {_at(v['market_data_at'])}" + (f" ({attribution})" if attribution else ""), f"{w['until']}: {_at(v['expires_at'])}",
             f"{w['sources']}: " + "; ".join(f"{s['title']} ({s['url']})" for s in v["sources"])]
    if v.get("responsible"):
        lines.append(f"{w['who']}: {v['responsible']}")
    if v["origin"] == "ai":
        lines.append(w["ai"])
    if notice:
        lines += ["", notice]
    return "\n".join(lines)


def fingerprint(words: str) -> str:
    return hashlib.sha256(words.encode("utf-8")).hexdigest()


def content_sha(v: Mapping[str, Any]) -> str:
    return fingerprint(json.dumps({k: v[k] for k in SignalIn.model_fields}, sort_keys=True, ensure_ascii=False, default=lambda x: x.astimezone(timezone.utc).isoformat() if isinstance(x, datetime) else str(x)))


__all__ = ["FRAMES", "SENTENCE", "SignalIn", "SignalTexts", "ask_of", "content_sha", "fingerprint", "price_problems", "ratios", "render", "text_problems", "value_problems"]
