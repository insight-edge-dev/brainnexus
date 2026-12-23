"""Typed financial visualization specifications (Mission 40, sandbox, pre-T00).

Every financial data point in a visual must carry typed metadata: currency, unit,
evidence provenance, calculation assumptions and synthetic/verified status. This
prevents the currency inconsistency defect (INR metrics with USD chart axes) and
fabricated source attribution defect.

Quality rubric integration: a visual with any ``FinancialDataPoint`` where
``verified is False`` and ``synthetic is False`` is a hard HOLD (evidence gap).
A visual where chart currency differs from metric currency is a hard REJECT.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Currency(str, Enum):
    INR = "INR"
    USD = "USD"
    EUR = "EUR"
    GBP = "GBP"


CURRENCY_SYMBOL: dict[str, str] = {
    "INR": "₹",
    "USD": "$",
    "EUR": "€",
    "GBP": "£",
}

LOCALE_FOR_CURRENCY: dict[str, str] = {
    "INR": "IN",
    "USD": "US",
    "EUR": "EU",
    "GBP": "GB",
}


class MetricUnit(str, Enum):
    ABSOLUTE = "absolute"
    PERCENTAGE = "percentage"
    RATIO = "ratio"
    MONTHS = "months"
    YEARS = "years"
    MULTIPLE = "multiple"


class CalculationMethod(str, Enum):
    OBSERVED = "observed"
    CALCULATED = "calculated"
    PROJECTED = "projected"
    HYPOTHETICAL = "hypothetical"
    ILLUSTRATIVE = "illustrative"


@dataclass(frozen=True)
class FinancialDataPoint:
    value: float
    currency: Currency = Currency.INR
    unit: MetricUnit = MetricUnit.ABSOLUTE
    label: str = ""
    source_evidence_id: str | None = None
    observation_timestamp: str | None = None
    calculation_method: CalculationMethod = CalculationMethod.ILLUSTRATIVE
    calculation_assumptions: str = ""
    synthetic: bool = True
    verified: bool = False

    @property
    def currency_symbol(self) -> str:
        return CURRENCY_SYMBOL.get(self.currency.value, self.currency.value)

    @property
    def locale(self) -> str:
        return LOCALE_FOR_CURRENCY.get(self.currency.value, "US")


@dataclass(frozen=True)
class FinancialVizSpec:
    """Typed specification for a single financial visualization."""
    title: str
    currency: Currency = Currency.INR
    data_points: tuple[FinancialDataPoint, ...] = ()
    time_period: str = ""
    disclaimer: str = "For educational purposes only. Not financial advice."
    source_attribution: str = ""
    synthetic: bool = True

    @property
    def currency_symbol(self) -> str:
        return CURRENCY_SYMBOL.get(self.currency.value, self.currency.value)

    @property
    def locale(self) -> str:
        return LOCALE_FOR_CURRENCY.get(self.currency.value, "US")

    def validate_currency_consistency(self) -> list[str]:
        """Return list of currency mismatch warnings."""
        issues: list[str] = []
        for dp in self.data_points:
            if dp.currency != self.currency and dp.unit == MetricUnit.ABSOLUTE:
                issues.append(
                    f"Data point '{dp.label}' uses {dp.currency.value} but viz spec uses {self.currency.value}"
                )
        return issues

    def validate_attribution(self) -> list[str]:
        """Return list of attribution issues (fabricated/unverified sources)."""
        issues: list[str] = []
        for dp in self.data_points:
            if dp.source_evidence_id is None and not dp.synthetic:
                issues.append(f"Data point '{dp.label}' claims non-synthetic but has no evidence ID")
            if dp.verified and dp.synthetic:
                issues.append(f"Data point '{dp.label}' cannot be both verified and synthetic")
        return issues

    def to_chart_kwargs(self) -> dict[str, Any]:
        return {
            "currency": self.currency_symbol,
            "locale": self.locale,
        }


def illustrative_compound_spec(
    *,
    principal: float = 10_000,
    rate: float = 0.12,
    years: int = 20,
    currency: Currency = Currency.INR,
) -> FinancialVizSpec:
    """Pre-built spec for the compound interest illustrative example."""
    compound_final = principal * (1 + rate) ** years
    simple_final = principal * (1 + rate * years)
    sym = CURRENCY_SYMBOL[currency.value]
    return FinancialVizSpec(
        title=f"Power of Compound Interest: {sym}{principal:,.0f}/month at {rate:.0%} for {years} years",
        currency=currency,
        data_points=(
            FinancialDataPoint(
                value=compound_final,
                currency=currency,
                label="Compound growth",
                calculation_method=CalculationMethod.ILLUSTRATIVE,
                calculation_assumptions=f"{sym}{principal:,.0f}/month, {rate:.0%} annual, {years} years compounded",
                synthetic=True,
            ),
            FinancialDataPoint(
                value=simple_final,
                currency=currency,
                label="Simple growth",
                calculation_method=CalculationMethod.ILLUSTRATIVE,
                calculation_assumptions=f"{sym}{principal:,.0f}/month, {rate:.0%} annual, {years} years simple",
                synthetic=True,
            ),
        ),
        time_period=f"{years} years",
        disclaimer="Illustrative example only. Actual returns depend on market conditions. Not financial advice.",
        source_attribution="Illustrative calculation (synthetic)",
        synthetic=True,
    )


__all__ = [
    "CalculationMethod",
    "Currency",
    "CURRENCY_SYMBOL",
    "FinancialDataPoint",
    "FinancialVizSpec",
    "LOCALE_FOR_CURRENCY",
    "MetricUnit",
    "illustrative_compound_spec",
]
