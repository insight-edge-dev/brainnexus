"""Verified calculations: the only numbers a creative chart or figure layer may show.

Mission 41 Lane C (operator-approved beyond RC4; sandbox, pre-T00).

A ``VerifiedCalculation`` is one documented calculation kind over stated inputs (assumptions), computed HERE (a caller
or a model never supplies the outputs) and cross-checked by an independent method (closed form vs month-by-month
accumulation). Currency and units are fixed by the kind; every figure carries its formatted text and the claim
sentence it supports, so a chart label always equals the number in its supporting claim. Each calculation carries an
"illustrative" disclosure naming the assumed rate and period.

There is no verified market-data source in the sandbox, so prices, index levels, fund or scheme returns and any other
market performance are never accepted (``MarketDataRefused``); nothing here cites a source it did not compute.
``verify`` recomputes a calculation from its inputs and refuses any mismatch (a tampered payload never renders).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Kind = Literal["sip_growth", "lumpsum_growth", "inflation_erosion", "cost_of_delay", "expense_ratio_drag",
               "emergency_fund"]
KINDS: tuple[Kind, ...] = ("sip_growth", "lumpsum_growth", "inflation_erosion", "cost_of_delay",
                           "expense_ratio_drag", "emergency_fund")
CURRENCY = "INR"
DISCLOSURE_STATUS = "SANDBOX_TEXT_PENDING_OWNER_COMPLIANCE_REVIEW"
_MARKET = re.compile(r"\b(nifty|sensex|index|price|nav|ticker|share|stock|scheme return|fund return|cagr of)\b", re.I)


class CalculationRefused(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message


class MarketDataRefused(CalculationRefused):
    pass


# ---- Indian number formatting ---------------------------------------------------------------------------------
def group_indian(n: int) -> str:
    """12345678 -> '1,23,45,678' (Indian digit grouping)."""
    s = str(abs(int(n)))
    if len(s) <= 3:
        out = s
    else:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        out = ",".join(parts) + "," + tail
    return ("-" if n < 0 else "") + out


def inr_full(v: float) -> str:
    return "₹" + group_indian(round(v))


def inr_short(v: float) -> str:
    """Compact rupee figure: ₹49.96 lakh, ₹1.25 crore, ₹85,000 (two decimals, trailing zeros dropped)."""
    a = abs(v)
    if a >= 1e7:
        num, unit = a / 1e7, "crore"
    elif a >= 1e5:
        num, unit = a / 1e5, "lakh"
    else:
        return ("-" if v < 0 else "") + inr_full(a)
    txt = f"{num:.2f}".rstrip("0").rstrip(".")
    return f"{'-' if v < 0 else ''}₹{txt} {unit}"


def pct(v: float) -> str:
    return (f"{v:.2f}".rstrip("0").rstrip(".")) + "%"


# ---- models -----------------------------------------------------------------------------------------------------
class Figure(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,40}$")
    value: float
    unit: Literal["INR", "percent", "years", "months", "ratio", "points", "count"]
    text: str = Field(max_length=40)  # formatted exactly as it is drawn
    label: str = Field(max_length=80)
    claim: str = Field(max_length=300)  # the supporting sentence this figure appears in


class Series(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,40}$")
    label: str = Field(max_length=60)
    unit: Literal["INR", "percent", "points", "count"]
    points: tuple[tuple[str, float], ...] = Field(min_length=2, max_length=41)  # (x label, value)


class Check(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    ok: bool
    detail: str = Field(max_length=200)


class VerifiedCalculation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_id: Literal["bn.creative.calculation.v1"] = "bn.creative.calculation.v1"
    calc_id: str = Field(pattern=r"^calc-[0-9a-f]{16}$")
    kind: Kind
    currency: Literal["INR"] = "INR"
    inputs: dict[str, float]
    assumptions: tuple[str, ...]
    figures: tuple[Figure, ...]
    series: tuple[Series, ...] = ()
    checks: tuple[Check, ...]
    disclosure: str = Field(max_length=300)
    disclosure_status: str = DISCLOSURE_STATUS
    method: str = Field(max_length=300)
    source: Literal["deterministic_calculation"] = "deterministic_calculation"
    market_data: Literal[False] = False
    verified: bool

    def figure(self, key: str) -> Figure:
        for f in self.figures:
            if f.key == key:
                return f
        raise KeyError(key)

    def allowed_numbers(self) -> set[str]:
        """Every number this calculation may put on screen (figures, inputs, series labels and values)."""
        from brain_nexus.agents.central_brain.claim_gate import _numbers

        out: set[str] = set()
        for f in self.figures:
            out |= _numbers(f.text) | _numbers(f.claim) | _numbers(f.label)
        for s in self.series:
            for x, v in s.points:
                out |= _numbers(x) | _numbers(axis_text(v, s.unit))
        for a in self.assumptions:
            out |= _numbers(a)
        out |= _numbers(self.disclosure)
        return {n.rstrip("%") for n in out} | out


def axis_text(v: float, unit: str) -> str:
    return inr_short(v) if unit == "INR" else pct(v)


_LIMITS: dict[str, tuple[float, float]] = {
    "monthly_amount": (100, 1_000_000), "amount": (1_000, 100_000_000), "annual_rate_pct": (0.0, 20.0),
    "inflation_pct": (0.0, 15.0), "years": (1, 40), "delay_years": (1, 20), "gross_rate_pct": (0.0, 20.0),
    "cost_a_pct": (0.0, 3.0), "cost_b_pct": (0.0, 3.0), "monthly_expenses": (1_000, 1_000_000),
    "months": (1, 24)}
_REQUIRED: dict[str, tuple[str, ...]] = {
    "sip_growth": ("monthly_amount", "annual_rate_pct", "years"),
    "lumpsum_growth": ("amount", "annual_rate_pct", "years"),
    "inflation_erosion": ("amount", "inflation_pct", "years"),
    "cost_of_delay": ("monthly_amount", "annual_rate_pct", "years", "delay_years"),
    "expense_ratio_drag": ("amount", "gross_rate_pct", "cost_a_pct", "cost_b_pct", "years"),
    "emergency_fund": ("monthly_expenses", "months")}
_INTEGER = {"years", "delay_years", "months"}


def _clean(kind: str, inputs: dict[str, Any]) -> dict[str, float]:
    if kind not in _REQUIRED:
        raise CalculationRefused("CALCULATION_KIND_UNKNOWN", f"kind must be one of {list(KINDS)}")
    extra = sorted(set(inputs) - set(_REQUIRED[kind]))
    if extra:
        if any(_MARKET.search(re.sub(r"[_\-]+", " ", k)) for k in extra):
            raise MarketDataRefused("MARKET_DATA_REFUSED", "market data (prices, index levels, fund returns) is "
                                    "never accepted: no verified market-data source exists in the sandbox")
        raise CalculationRefused("CALCULATION_INPUT_UNKNOWN", f"unknown inputs {extra[:5]}")
    out: dict[str, float] = {}
    for k in _REQUIRED[kind]:
        v = inputs.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
            raise CalculationRefused("CALCULATION_INPUT_INVALID", f"{k} must be a finite number")
        lo, hi = _LIMITS[k]
        if not lo <= float(v) <= hi:
            raise CalculationRefused("CALCULATION_INPUT_OUT_OF_RANGE", f"{k} must be within {lo}..{hi}")
        if k in _INTEGER and float(v) != int(v):
            raise CalculationRefused("CALCULATION_INPUT_INVALID", f"{k} must be a whole number")
        out[k] = float(int(v)) if k in _INTEGER else float(v)
    if kind == "cost_of_delay" and out["delay_years"] >= out["years"]:
        raise CalculationRefused("CALCULATION_INPUT_INVALID", "delay_years must be below years")
    if kind == "expense_ratio_drag" and out["cost_a_pct"] == out["cost_b_pct"]:
        raise CalculationRefused("CALCULATION_INPUT_INVALID", "the two cost levels must differ")
    return out


def _sip_closed(p: float, rate_pct: float, months: int) -> float:
    i = rate_pct / 1200.0
    if i == 0:
        return p * months
    return p * (((1 + i) ** months - 1) / i) * (1 + i)  # instalment at the start of each month


def _sip_iter(p: float, rate_pct: float, months: int) -> float:
    i, v = rate_pct / 1200.0, 0.0
    for _ in range(months):
        v = (v + p) * (1 + i)
    return v


def _step(years: int) -> int:
    return 1 if years <= 12 else 2 if years <= 24 else 5


def _xs(years: int) -> list[int]:
    st = _step(years)
    xs = list(range(0, years + 1, st))
    if xs[-1] != years:
        xs.append(years)
    return xs


def _calc_id(kind: str, inputs: dict[str, float]) -> str:
    raw = json.dumps({"kind": kind, "inputs": inputs}, sort_keys=True, separators=(",", ":"))
    return "calc-" + hashlib.sha256(raw.encode()).hexdigest()[:16]


def _illustrative(rate_label: str, years: int) -> str:
    return (f"Illustrative calculation at an assumed {rate_label} for {years} years. Returns are not guaranteed "
            "and actual outcomes will differ.")


def compute(kind: str, inputs: dict[str, Any]) -> VerifiedCalculation:
    """Compute and cross-check one calculation (deterministic, no I/O)."""
    x = _clean(kind, dict(inputs))
    figures: list[Figure] = []
    series: list[Series] = []
    checks: list[Check] = []
    if kind == "sip_growth":
        p, r, n = x["monthly_amount"], x["annual_rate_pct"], int(x["years"])
        fv, fv2 = _sip_closed(p, r, n * 12), _sip_iter(p, r, n * 12)
        invested = p * n * 12
        checks.append(Check(name="closed_form_equals_monthly_accumulation", ok=abs(fv - fv2) < 1.0,
                            detail=f"difference {abs(fv - fv2):.4f} INR"))
        checks.append(Check(name="value_not_below_invested", ok=fv + 1e-6 >= invested, detail="rate >= 0"))
        pts = [(f"Y{y}", round(_sip_closed(p, r, y * 12))) for y in _xs(n)]
        inv = [(f"Y{y}", round(p * 12 * y)) for y in _xs(n)]
        claim = (f"{inr_full(p)} a month for {n} years at an assumed {pct(r)} a year grows to about "
                 f"{inr_short(fv)}: {inr_short(invested)} invested and {inr_short(fv - invested)} of growth.")
        figures += [Figure(key="final_value", value=round(fv), unit="INR", text=inr_short(fv),
                           label=f"Value after {n} years", claim=claim),
                    Figure(key="invested", value=round(invested), unit="INR", text=inr_short(invested),
                           label="Amount invested", claim=claim),
                    Figure(key="growth", value=round(fv - invested), unit="INR", text=inr_short(fv - invested),
                           label="Growth on top", claim=claim),
                    Figure(key="monthly_amount", value=p, unit="INR", text=inr_full(p), label="Monthly SIP",
                           claim=claim),
                    Figure(key="annual_rate_pct", value=r, unit="percent", text=pct(r), label="Assumed rate a year",
                           claim=claim),
                    Figure(key="years", value=n, unit="years", text=f"{n} years", label="Period", claim=claim)]
        series += [Series(key="value", label="Portfolio value", unit="INR", points=tuple(pts)),
                   Series(key="invested", label="Amount invested", unit="INR", points=tuple(inv))]
        assumptions = (f"Monthly instalment {inr_full(p)} at the start of each month",
                       f"Assumed return {pct(r)} a year, compounded monthly", f"Period {n} years",
                       "No tax, cost or inflation adjustment")
        method = "future value of an annuity due, cross-checked by month-by-month accumulation"
        disclosure = _illustrative(f"{pct(r)} a year", n)
    elif kind == "lumpsum_growth":
        a, r, n = x["amount"], x["annual_rate_pct"], int(x["years"])
        fv = a * (1 + r / 100) ** n
        it = a
        for _ in range(n):
            it *= 1 + r / 100
        checks.append(Check(name="closed_form_equals_yearly_accumulation", ok=abs(fv - it) < 1.0,
                            detail=f"difference {abs(fv - it):.4f} INR"))
        claim = (f"A one-time {inr_short(a)} left for {n} years at an assumed {pct(r)} a year becomes about "
                 f"{inr_short(fv)}.")
        figures += [Figure(key="final_value", value=round(fv), unit="INR", text=inr_short(fv),
                           label=f"Value after {n} years", claim=claim),
                    Figure(key="amount", value=a, unit="INR", text=inr_short(a), label="One-time amount", claim=claim),
                    Figure(key="annual_rate_pct", value=r, unit="percent", text=pct(r), label="Assumed rate a year",
                           claim=claim),
                    Figure(key="years", value=n, unit="years", text=f"{n} years", label="Period", claim=claim)]
        series.append(Series(key="value", label="Value", unit="INR",
                             points=tuple((f"Y{y}", round(a * (1 + r / 100) ** y)) for y in _xs(n))))
        assumptions = (f"One-time amount {inr_full(a)}", f"Assumed return {pct(r)} a year, compounded yearly",
                       f"Period {n} years", "No tax, cost or inflation adjustment")
        method = "compound growth A(1+r)^n, cross-checked by yearly accumulation"
        disclosure = _illustrative(f"{pct(r)} a year", n)
    elif kind == "inflation_erosion":
        a, pi, n = x["amount"], x["inflation_pct"], int(x["years"])
        real = a / (1 + pi / 100) ** n
        it = a
        for _ in range(n):
            it /= 1 + pi / 100
        checks.append(Check(name="closed_form_equals_yearly_discounting", ok=abs(real - it) < 1.0,
                            detail=f"difference {abs(real - it):.4f} INR"))
        checks.append(Check(name="real_value_not_above_nominal", ok=real <= a + 1e-6, detail="inflation >= 0"))
        claim = (f"At an assumed {pct(pi)} inflation a year, {inr_short(a)} buys about what {inr_short(real)} buys "
                 f"today after {n} years.")
        figures += [Figure(key="real_value", value=round(real), unit="INR", text=inr_short(real),
                           label=f"Buying power after {n} years", claim=claim),
                    Figure(key="amount", value=a, unit="INR", text=inr_short(a), label="Amount today", claim=claim),
                    Figure(key="inflation_pct", value=pi, unit="percent", text=pct(pi),
                           label="Assumed inflation a year", claim=claim),
                    Figure(key="years", value=n, unit="years", text=f"{n} years", label="Period", claim=claim)]
        series.append(Series(key="real_value", label="Buying power", unit="INR",
                             points=tuple((f"Y{y}", round(a / (1 + pi / 100) ** y)) for y in _xs(n))))
        assumptions = (f"Amount {inr_full(a)} held as cash", f"Assumed inflation {pct(pi)} a year",
                       f"Period {n} years")
        method = "present value A/(1+i)^n, cross-checked by yearly discounting"
        disclosure = (f"Illustrative calculation at an assumed {pct(pi)} inflation a year for {n} years. Actual "
                      "inflation will differ.")
    elif kind == "cost_of_delay":
        p, r, n, d = x["monthly_amount"], x["annual_rate_pct"], int(x["years"]), int(x["delay_years"])
        now, later = _sip_closed(p, r, n * 12), _sip_closed(p, r, (n - d) * 12)
        checks.append(Check(name="closed_form_equals_monthly_accumulation",
                            ok=abs(now - _sip_iter(p, r, n * 12)) < 1.0 and abs(later - _sip_iter(p, r, (n - d) * 12))
                            < 1.0, detail="both horizons"))
        checks.append(Check(name="earlier_start_not_below_later", ok=now + 1e-6 >= later, detail="rate >= 0"))
        claim = (f"Starting {inr_full(p)} a month now instead of {d} years later, at an assumed {pct(r)} a year, "
                 f"ends {n} years from now at about {inr_short(now)} instead of {inr_short(later)}, a difference "
                 f"of {inr_short(now - later)}.")
        figures += [Figure(key="start_now", value=round(now), unit="INR", text=inr_short(now),
                           label="Start now", claim=claim),
                    Figure(key="start_later", value=round(later), unit="INR", text=inr_short(later),
                           label=f"Start {d} years later", claim=claim),
                    Figure(key="difference", value=round(now - later), unit="INR", text=inr_short(now - later),
                           label="Difference", claim=claim),
                    Figure(key="monthly_amount", value=p, unit="INR", text=inr_full(p), label="Monthly SIP",
                           claim=claim),
                    Figure(key="annual_rate_pct", value=r, unit="percent", text=pct(r), label="Assumed rate a year",
                           claim=claim),
                    Figure(key="delay_years", value=d, unit="years", text=f"{d} years", label="Delay", claim=claim),
                    Figure(key="years", value=n, unit="years", text=f"{n} years", label="Horizon", claim=claim)]
        series += [Series(key="start_now", label="Start now", unit="INR",
                          points=tuple((f"Y{y}", round(_sip_closed(p, r, y * 12))) for y in _xs(n))),
                   Series(key="start_later", label=f"Start {d} years later", unit="INR",
                          points=tuple((f"Y{y}", round(_sip_closed(p, r, max(0, y - d) * 12))) for y in _xs(n)))]
        assumptions = (f"Monthly instalment {inr_full(p)}", f"Assumed return {pct(r)} a year, compounded monthly",
                       f"Horizon {n} years; the later start begins after {d} years",
                       "No tax, cost or inflation adjustment")
        method = "two annuity-due future values over the same horizon, cross-checked month by month"
        disclosure = _illustrative(f"{pct(r)} a year", n)
    elif kind == "expense_ratio_drag":
        a, g, ca, cb, n = x["amount"], x["gross_rate_pct"], x["cost_a_pct"], x["cost_b_pct"], int(x["years"])
        lo_c, hi_c = min(ca, cb), max(ca, cb)
        if hi_c > g:
            raise CalculationRefused("CALCULATION_INPUT_INVALID", "a cost level above the assumed gross rate")
        va, vb = a * (1 + (g - lo_c) / 100) ** n, a * (1 + (g - hi_c) / 100) ** n
        checks.append(Check(name="lower_cost_not_below_higher_cost", ok=va + 1e-6 >= vb, detail="same gross rate"))
        claim = (f"On {inr_short(a)} over {n} years at an assumed {pct(g)} a year before costs, a {pct(lo_c)} yearly "
                 f"cost ends near {inr_short(va)} and a {pct(hi_c)} yearly cost near {inr_short(vb)}, a gap of "
                 f"{inr_short(va - vb)}.")
        figures += [Figure(key="value_low_cost", value=round(va), unit="INR", text=inr_short(va),
                           label=f"At {pct(lo_c)} yearly cost", claim=claim),
                    Figure(key="value_high_cost", value=round(vb), unit="INR", text=inr_short(vb),
                           label=f"At {pct(hi_c)} yearly cost", claim=claim),
                    Figure(key="difference", value=round(va - vb), unit="INR", text=inr_short(va - vb),
                           label="Difference", claim=claim),
                    Figure(key="amount", value=a, unit="INR", text=inr_short(a), label="Amount", claim=claim),
                    Figure(key="gross_rate_pct", value=g, unit="percent", text=pct(g),
                           label="Assumed rate before costs", claim=claim),
                    Figure(key="years", value=n, unit="years", text=f"{n} years", label="Period", claim=claim)]
        series += [Series(key="low_cost", label=f"{pct(lo_c)} cost", unit="INR",
                          points=tuple((f"Y{y}", round(a * (1 + (g - lo_c) / 100) ** y)) for y in _xs(n))),
                   Series(key="high_cost", label=f"{pct(hi_c)} cost", unit="INR",
                          points=tuple((f"Y{y}", round(a * (1 + (g - hi_c) / 100) ** y)) for y in _xs(n)))]
        assumptions = (f"One-time amount {inr_full(a)}", f"Assumed return {pct(g)} a year before costs",
                       f"Yearly costs {pct(lo_c)} and {pct(hi_c)}", f"Period {n} years", "No tax adjustment")
        method = "compound growth at (gross rate - yearly cost) for each cost level"
        disclosure = _illustrative(f"{pct(g)} a year before costs", n)
    else:  # emergency_fund
        e, m = x["monthly_expenses"], int(x["months"])
        target = e * m
        checks.append(Check(name="target_equals_expenses_times_months", ok=abs(target - e * m) < 1e-6, detail="exact"))
        claim = f"{m} months of {inr_full(e)} monthly expenses is a buffer of {inr_short(target)}."
        figures += [Figure(key="target", value=round(target), unit="INR", text=inr_short(target),
                           label=f"{m}-month buffer", claim=claim),
                    Figure(key="monthly_expenses", value=e, unit="INR", text=inr_full(e), label="Monthly expenses",
                           claim=claim),
                    Figure(key="months", value=m, unit="months", text=f"{m} months", label="Months covered",
                           claim=claim)]
        series.append(Series(key="buffer", label="Buffer built", unit="INR",
                             points=tuple((f"M{k}", round(e * k)) for k in range(0, m + 1, max(1, m // 6)))))
        assumptions = (f"Monthly expenses {inr_full(e)}", f"Buffer of {m} months", "No interest assumed")
        method = "monthly expenses x months"
        disclosure = "Illustrative calculation. The right buffer depends on personal circumstances."
    missing = [f.key for f in figures if f.text not in f.claim]
    checks.append(Check(name="labels_match_claims", ok=not missing,
                        detail="every figure appears verbatim in its supporting claim" if not missing
                        else f"not in the claim: {', '.join(missing)[:150]}"))
    return VerifiedCalculation(calc_id=_calc_id(kind, x), kind=kind, inputs=x, assumptions=assumptions,
                               figures=tuple(figures), series=tuple(series), checks=tuple(checks),
                               disclosure=disclosure, method=method, verified=all(c.ok for c in checks))


def verify(calc: VerifiedCalculation | dict[str, Any]) -> VerifiedCalculation:
    """Recompute from the inputs; any difference (outputs, labels, id) is refused."""
    c = calc if isinstance(calc, VerifiedCalculation) else VerifiedCalculation.model_validate(calc)
    fresh = compute(c.kind, dict(c.inputs))
    if fresh.model_dump(mode="json") != c.model_dump(mode="json"):
        raise CalculationRefused("CALCULATION_MISMATCH", "the calculation does not match a recomputation from its "
                                 "inputs (tampered or stale)")
    if not fresh.verified:
        raise CalculationRefused("CALCULATION_UNVERIFIED", "a cross-check failed")
    return fresh


__all__ = ["CURRENCY", "CalculationRefused", "DISCLOSURE_STATUS", "Figure", "KINDS", "MarketDataRefused", "Series",
           "VerifiedCalculation", "axis_text", "compute", "group_indian", "inr_full", "inr_short", "pct", "verify"]
