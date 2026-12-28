"""Supplied data for data visualizations and market updates (Mission 43 Lane B, operator OP-13/OP-16, beyond RC4).

A ``SourcedDataset`` is a small table a caller supplies WITH its source, its date and the right to use it. This module
never fetches, estimates or completes a value: it formats what was supplied, derives plain arithmetic from it (change,
highest, lowest, gap) and writes the sentence each figure is quoted in. It has the reading interface of
``finance.VerifiedCalculation`` (figures, series, disclosure), so every rule about numbers on screen applies unchanged:
a number that is not in the data set or derived from it here is refused, and ``verify`` recomputes everything.

What "verified" means here: the figures on screen equal the supplied table. Whether the table itself is right rests on
the named source and on the human review; the source and the date are therefore printed next to the figures.

Market data (``market=True``) is accepted only from a licensed feed, an official publication or the client's own
records, with the time it is as of, and never older than ``MARKET_MAX_AGE_DAYS`` when the brief is written. Example
values (``basis="sample"``) are allowed for layout work and say so on the picture itself.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import UTC, date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from brain_nexus.media.creative import finance as fin

Shape = Literal["trend", "compare", "snapshot"]
Unit = Literal["INR", "percent", "points", "count"]
Basis = Literal["licensed_feed", "official_publication", "client_records", "sample"]
MARKET_MAX_AGE_DAYS = 4  # a long weekend; an older "update" is history, not an update
SAMPLE_NOTE = "Sample figures for layout review, not real values."
_MARKET = re.compile(r"\b(nifty|sensex|(index|closing|opening) (level|value|price|close)s?|(share|stock|gold|silver|oil|bitcoin) prices?|"
                     r"stocks?|nav|ticker|exchange rates?|(fund|scheme|market) returns?|market cap\w*)\b", re.I)
PAST_NOTE = "Past values do not show future results."


class _M(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class DataSource(_M):
    name: str = Field(min_length=2, max_length=90)
    basis: Basis
    as_of: date  # the day the values describe
    as_of_time: str = Field(default="", max_length=20, pattern=r"^$|^\d{2}:\d{2}( [A-Z]{2,4})?$")
    reference: str = Field(default="", max_length=200)  # document, page or feed id: kept as evidence, not drawn


class DataRow(_M):
    label: str = Field(min_length=1, max_length=26)
    value: float
    previous: float | None = None  # snapshot only: the value it is compared with

    @model_validator(mode="after")
    def _finite(self) -> DataRow:
        if any(v is not None and (not math.isfinite(v) or abs(v) > 1e15) for v in (self.value, self.previous)):
            raise ValueError("values must be finite numbers")
        return self


class DataRequest(_M):
    title: str = Field(min_length=4, max_length=70)
    measure: str = Field(min_length=2, max_length=60)  # what the values measure, e.g. "Closing level"
    unit: Unit
    shape: Shape
    rows: tuple[DataRow, ...] = Field(min_length=2, max_length=12)
    source: DataSource
    market: bool = False
    compared_with: str = Field(default="previous close", max_length=40)  # snapshot: what ``previous`` is

    @model_validator(mode="after")
    def _shape(self) -> DataRequest:
        if self.shape == "trend" and len(self.rows) < 3:
            raise ValueError("a trend needs three rows or more")
        if self.shape == "compare" and len(self.rows) > 8:
            raise ValueError("a comparison holds at most eight rows")
        if self.shape == "snapshot" and (len(self.rows) > 6 or any(r.previous is None or r.previous <= 0
                                                                   for r in self.rows)):
            raise ValueError("a snapshot holds two to six rows, each with a positive previous value")
        if self.shape != "snapshot" and any(r.previous is not None for r in self.rows):
            raise ValueError("previous values belong to a snapshot")
        if len({r.label for r in self.rows}) != len(self.rows):
            raise ValueError("row labels must differ")
        return self


class SourcedDataset(_M):
    schema_id: Literal["bn.creative.dataset.v1"] = "bn.creative.dataset.v1"
    calc_id: str = Field(pattern=r"^data-[0-9a-f]{16}$")
    kind: Literal["dataset_trend", "dataset_compare", "dataset_snapshot"]
    request: DataRequest
    assumptions: tuple[str, ...] = ()
    figures: tuple[fin.Figure, ...]
    series: tuple[fin.Series, ...]
    changes: tuple[tuple[str, str, int], ...] = ()  # snapshot: (label, "+0.42%", direction)
    disclosure: str = Field(max_length=300)
    disclosure_status: str = fin.DISCLOSURE_STATUS
    method: str = "supplied values with their source; changes and gaps are plain arithmetic on them"
    source: Literal["supplied_dataset"] = "supplied_dataset"
    market_data: bool
    sample: bool
    verified: Literal[True] = True

    def figure(self, key: str) -> fin.Figure:
        for f in self.figures:
            if f.key == key:
                return f
        raise KeyError(key)


def _signed(v: float, unit: str) -> str:
    t = value_text(abs(v), unit)
    return ("+" if v > 0 else "-" if v < 0 else "") + t


def value_text(v: float, unit: str) -> str:
    """A value as it is drawn: never rounded further than two decimals, and never shortened when that hides digits."""
    if unit == "percent":
        return fin.pct(v)
    neg, a = v < 0, round(abs(v), 2)
    if unit == "INR" and a >= 1e5 and abs(round(a / (1e7 if a >= 1e7 else 1e5), 2) * (1e7 if a >= 1e7 else 1e5) - a) < 0.005:
        return fin.inr_short(v)
    whole = int(a)
    frac = f"{a - whole:.2f}"[1:]
    if round(a - whole, 2) >= 1:  # 0.999 rounds up
        whole, frac = whole + 1, ".00"
    body = fin.group_indian(whole) + ("" if frac == ".00" else frac)
    return ("-" if neg else "") + ("₹" if unit == "INR" else "") + body


def _day(s: DataSource) -> str:
    return f"{s.as_of.day} {s.as_of:%b %Y}" + (f", {s.as_of_time}" if s.as_of_time else "")


def _id(req: DataRequest) -> str:
    raw = json.dumps(req.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "data-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def build(req: DataRequest) -> SourcedDataset:
    """Figures, series and sentences of a supplied table (deterministic; no clock)."""
    u, rows, src = req.unit, req.rows, req.source
    figs: list[fin.Figure] = []
    unit: Any = u

    def add(key: str, v: float, text: str, label: str, claim: str, fu: Any = None) -> None:
        figs.append(fin.Figure(key=key, value=v, unit=fu or unit, text=text, label=label[:80], claim=claim[:300]))

    changes: tuple[tuple[str, str, int], ...] = ()
    if req.shape == "trend":
        a, b = rows[0], rows[-1]
        hi, lo = max(rows, key=lambda r: r.value), min(rows, key=lambda r: r.value)
        ta, tb = value_text(a.value, u), value_text(b.value, u)
        if u == "percent":
            ch = _signed(round(b.value - a.value, 2), "percent").rstrip("%") + " percentage points"
        elif a.value > 0:
            ch = _signed(round((b.value / a.value - 1) * 100, 2), "percent")
        else:
            ch = _signed(b.value - a.value, u)
        claim = f"{req.measure}: {tb} ({b.label}), compared with {ta} ({a.label}): {ch}."
        add("latest", b.value, tb, f"{req.measure}, {b.label}", claim)
        add("first", a.value, ta, a.label, claim)
        add("change", b.value - a.value, ch, f"Change since {a.label}", claim, "ratio")
        add("highest", hi.value, value_text(hi.value, u), f"Highest: {hi.label}",
            f"The highest value shown is {value_text(hi.value, u)} ({hi.label}).")
        add("lowest", lo.value, value_text(lo.value, u), f"Lowest: {lo.label}",
            f"The lowest value shown is {value_text(lo.value, u)} ({lo.label}).")
    elif req.shape == "compare":
        hi, lo = max(rows, key=lambda r: r.value), min(rows, key=lambda r: r.value)
        gap = value_text(hi.value - lo.value, u) if u != "percent" else \
            fin.pct(hi.value - lo.value).rstrip("%") + " percentage points"
        claim = (f"{req.measure}: {hi.label} is highest at {value_text(hi.value, u)} and {lo.label} is lowest at "
                 f"{value_text(lo.value, u)}, a gap of {gap}.")
        add("latest", hi.value, value_text(hi.value, u), f"{hi.label}, highest", claim)
        add("lowest", lo.value, value_text(lo.value, u), f"{lo.label}, lowest", claim)
        add("gap", hi.value - lo.value, gap, "Gap", claim, "ratio")
    else:
        out = []
        for i, r in enumerate(rows):
            d = round((r.value / float(r.previous or 1) - 1) * 100, 2)
            ch, t = _signed(d, "percent") if d else "0%", value_text(r.value, u)
            out.append((r.label, ch, (d > 0) - (d < 0)))
            claim = f"{r.label}: {t}, {ch} against the {req.compared_with}."
            add("latest" if i == 0 else f"row_{i + 1}", r.value, t, f"{r.label}, {ch} vs {req.compared_with}", claim)
        changes = tuple(out)
    note = [f"Source: {src.name}, {_day(src)}."]
    if src.basis == "sample":
        note.insert(0, SAMPLE_NOTE)
    if req.market:
        note.append(PAST_NOTE)
    for f in figs:
        if f.text not in f.claim:
            raise fin.CalculationRefused("DATASET_TEXT", f"the sentence of {f.key} is too long: shorten the labels")
    return SourcedDataset(
        calc_id=_id(req), kind=f"dataset_{req.shape}", request=req, figures=tuple(figs),  # type: ignore[arg-type]
        series=(fin.Series(key="supplied", label=req.measure, unit=unit,
                           points=tuple((r.label, r.value) for r in rows)),),
        changes=changes, disclosure=" ".join(note), market_data=req.market, sample=src.basis == "sample")


def accept(req: DataRequest, *, today: date | None = None) -> SourcedDataset:
    """Entry check when a brief is written: no future date, and a market update is recent."""
    today = today or datetime.now(UTC).date()
    age = (today - req.source.as_of).days
    if age < -1:  # one day of tolerance for time zones east of UTC
        raise fin.CalculationRefused("DATASET_DATE_IN_FUTURE", "the data is dated in the future")
    if req.market and age > MARKET_MAX_AGE_DAYS:
        raise fin.MarketDataRefused("MARKET_DATA_STALE", f"the values are {age} days old; a market update takes "
                                    f"values at most {MARKET_MAX_AGE_DAYS} days old")
    if not req.market and _MARKET.search(f"{req.title} {req.measure}"):
        raise fin.MarketDataRefused("MARKET_DATA_NOT_DECLARED", "this looks like market data: declare market=true so "
                                    "its date and source rules apply")
    return build(req)


def verify(ds: SourcedDataset) -> SourcedDataset:
    fresh = build(ds.request)
    if fresh.model_dump(mode="json") != ds.model_dump(mode="json"):
        raise fin.CalculationRefused("CALCULATION_MISMATCH", "the data set does not match a rebuild from its rows "
                                     "(tampered or stale)")
    return fresh


Numbers = fin.VerifiedCalculation | SourcedDataset


def verify_any(n: Numbers) -> Numbers:
    return verify(n) if isinstance(n, SourcedDataset) else fin.verify(n)


def point_text(n: Numbers, v: float) -> str:
    """A series value as milestones show it."""
    if isinstance(n, SourcedDataset):
        return value_text(v, n.request.unit)
    return fin.inr_short(v) if n.series[0].unit == "INR" else str(v)


__all__ = ["DataRequest", "DataRow", "DataSource", "MARKET_MAX_AGE_DAYS", "Numbers", "PAST_NOTE", "SAMPLE_NOTE",
           "SourcedDataset", "accept", "build", "point_text", "value_text", "verify", "verify_any"]
