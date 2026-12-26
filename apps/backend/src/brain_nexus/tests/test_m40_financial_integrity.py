"""Adversarial regression tests for the 11 creative output defects (Mission 40, sandbox, pre-T00).

Each test targets a specific operator-identified defect from the benchmark review:
D1  Currency inconsistency: INR metrics with USD chart axes
D2  Fabricated source attribution: naming real entities without evidence
D3  Excessive empty space: editorial right panel wasting >30% width
D4  Basic text cards: carousel cover without visual content
D5  Financial accuracy hard HOLD: unverified non-synthetic data point
D6  Currency symbol in _fmt: defaults to ₹ for INR locale
D7  FinancialVizSpec currency consistency validation
D8  FinancialVizSpec attribution validation
D9  Quality rubric financial_accuracy catches fabricated sources
D10 Quality rubric hold flag triggers on financial accuracy failure
D11 Chart generators accept and use currency parameter
"""

from __future__ import annotations

import pytest

from brain_nexus.agents.central_brain.quality_rubric import (
    Score,
    assess_output,
    financial_accuracy,
)
from brain_nexus.media.render.compositor.charts import _fmt, compound_growth_chart, bar_chart, donut_chart
from brain_nexus.media.render.compositor.financial_spec import (
    CalculationMethod,
    Currency,
    FinancialDataPoint,
    FinancialVizSpec,
    MetricUnit,
    illustrative_compound_spec,
)


class TestCurrencyFormatting:
    """D1, D6, D11: Currency symbol must match across all chart elements."""

    def test_fmt_defaults_to_inr(self) -> None:
        assert _fmt(10_000).startswith("₹")

    def test_fmt_inr_lakhs(self) -> None:
        result = _fmt(2_40_000, currency="₹", locale="IN")
        assert "₹" in result
        assert "L" in result
        assert "$" not in result

    def test_fmt_inr_crores(self) -> None:
        result = _fmt(1_50_00_000, currency="₹", locale="IN")
        assert "Cr" in result
        assert "$" not in result

    def test_fmt_usd_explicit(self) -> None:
        result = _fmt(150_000, currency="$", locale="US")
        assert result.startswith("$")
        assert "₹" not in result

    def test_compound_chart_uses_inr(self) -> None:
        svg = compound_growth_chart(10_000, 0.12, 20, currency="₹", locale="IN")
        assert "₹" in svg
        assert "$" not in svg

    def test_compound_chart_uses_usd_when_asked(self) -> None:
        svg = compound_growth_chart(10_000, 0.12, 20, currency="$", locale="US")
        assert "$" in svg
        assert "₹" not in svg

    def test_bar_chart_uses_currency(self) -> None:
        svg = bar_chart(["A", "B"], [1000, 2000], currency="₹", locale="IN")
        assert "₹" in svg

    def test_bar_chart_value_format_override(self) -> None:
        svg = bar_chart(["A"], [100], value_format="{:.1f}%")
        assert "%" in svg
        assert "₹" not in svg

    def test_donut_chart_renders_segments(self) -> None:
        svg = donut_chart([("Equity", 60, "#2563eb"), ("Debt", 40, "#94a3b8")])
        assert "<svg" in svg
        assert "circle" in svg

    def test_donut_chart_center_label(self) -> None:
        svg = donut_chart(
            [("A", 50, "#000"), ("B", 50, "#fff")],
            center_label="Total",
        )
        assert "Total" in svg

    def test_donut_chart_empty_returns_svg(self) -> None:
        svg = donut_chart([])
        assert "<svg" in svg

    def test_compound_chart_rate_normalization_percentage(self) -> None:
        svg = compound_growth_chart(10_000, 12, 25, currency="₹", locale="IN")
        assert "₹" in svg
        assert "Cr" not in svg


class TestFinancialVizSpec:
    """D5, D7, D8: Typed financial visualization specifications."""

    def test_currency_consistency_pass(self) -> None:
        spec = FinancialVizSpec(
            title="Test",
            currency=Currency.INR,
            data_points=(
                FinancialDataPoint(value=1000, currency=Currency.INR, label="A"),
                FinancialDataPoint(value=2000, currency=Currency.INR, label="B"),
            ),
        )
        assert spec.validate_currency_consistency() == []

    def test_currency_consistency_fail_mixed(self) -> None:
        spec = FinancialVizSpec(
            title="Test",
            currency=Currency.INR,
            data_points=(
                FinancialDataPoint(value=24_00_000, currency=Currency.INR, label="₹24L metric"),
                FinancialDataPoint(value=96_000, currency=Currency.USD, label="$96K chart point"),
            ),
        )
        issues = spec.validate_currency_consistency()
        assert len(issues) == 1
        assert "USD" in issues[0] and "INR" in issues[0]

    def test_attribution_pass_synthetic(self) -> None:
        spec = FinancialVizSpec(
            title="Test",
            data_points=(
                FinancialDataPoint(value=1000, synthetic=True, verified=False),
            ),
        )
        assert spec.validate_attribution() == []

    def test_attribution_fail_no_evidence(self) -> None:
        spec = FinancialVizSpec(
            title="Test",
            data_points=(
                FinancialDataPoint(value=1000, synthetic=False, source_evidence_id=None, label="Missing"),
            ),
        )
        issues = spec.validate_attribution()
        assert any("evidence ID" in i for i in issues)

    def test_attribution_fail_verified_and_synthetic(self) -> None:
        spec = FinancialVizSpec(
            title="Test",
            data_points=(
                FinancialDataPoint(value=1000, synthetic=True, verified=True, label="Conflict"),
            ),
        )
        issues = spec.validate_attribution()
        assert any("verified and synthetic" in i for i in issues)

    def test_illustrative_spec_is_synthetic(self) -> None:
        spec = illustrative_compound_spec()
        assert spec.synthetic is True
        assert all(dp.synthetic for dp in spec.data_points)
        assert all(dp.calculation_method == CalculationMethod.ILLUSTRATIVE for dp in spec.data_points)
        assert spec.validate_currency_consistency() == []

    def test_to_chart_kwargs(self) -> None:
        spec = illustrative_compound_spec(currency=Currency.INR)
        kw = spec.to_chart_kwargs()
        assert kw["currency"] == "₹"
        assert kw["locale"] == "IN"


class TestFabricatedAttribution:
    """D2, D9: Fabricated source attribution must be caught."""

    @pytest.mark.parametrize("text", [
        "HDFC Bank target price ₹2,100",
        "NSE sector data shows growth",
        "Top analysts recommend buying Infosys",
        "As per broker report from Motilal Oswal",
        "Based on internal research at Goldman Sachs",
    ])
    def test_fabricated_source_hold(self, text: str) -> None:
        result = financial_accuracy(text)
        assert result.score == 1, f"Should HOLD on fabricated source: {text}"
        assert "HOLD" in result.feedback

    @pytest.mark.parametrize("text", [
        "Illustrative calculation (synthetic)",
        "Educational content only. Not financial advice.",
        "Source: Hypothetical example for demonstration",
        "Data: Synthetic sample, not real market data",
    ])
    def test_clean_attribution_pass(self, text: str) -> None:
        result = financial_accuracy(text)
        assert result.score >= 3, f"Should pass clean attribution: {text}"


class TestQualityRubricHold:
    """D10: Financial accuracy failures are hard HOLD conditions."""

    def test_hold_on_fabricated_source(self) -> None:
        result = assess_output(
            "HDFC Bank target price is ₹2,100 for Q4 FY26. Analysts recommend buying.",
            financial=True,
        )
        assert result.hold is True

    def test_no_hold_on_clean_content(self) -> None:
        result = assess_output(
            "Compound interest means interest earns interest. Educational content only. "
            "Not financial advice. Source: illustrative calculation.",
            financial=True,
        )
        assert result.hold is False

    def test_hold_with_mixed_currency_spec(self) -> None:
        spec = FinancialVizSpec(
            title="Test",
            currency=Currency.INR,
            data_points=(
                FinancialDataPoint(value=96_000, currency=Currency.USD, label="chart"),
            ),
        )
        result = assess_output(
            "Compound interest growth chart. Source: illustrative calculation. Not financial advice.",
            financial=True,
            viz_spec=spec,
        )
        assert result.hold is True


class TestTemplateDefects:
    """D3, D4: Template layout defect regression."""

    def test_editorial_no_right_panel(self) -> None:
        from brain_nexus.media.render.compositor.templates import editorial_news
        html = editorial_news(headline="Test", body="Body text", source="Synthetic")
        assert "right-panel" not in html
        assert "accent-bar" in html

    def test_editorial_accepts_key_points(self) -> None:
        from brain_nexus.media.render.compositor.templates import editorial_news
        html = editorial_news(
            headline="Test",
            key_points=["Point 1", "Point 2", "Point 3"],
        )
        assert "key-points" in html
        assert "Point 1" in html

    def test_editorial_accepts_chart(self) -> None:
        from brain_nexus.media.render.compositor.templates import editorial_news
        html = editorial_news(
            headline="Test",
            chart_svg='<svg><text>Chart</text></svg>',
        )
        assert "chart-area" in html

    def test_carousel_cover_has_visual_elements(self) -> None:
        from brain_nexus.media.render.compositor.templates import carousel_cover
        html = carousel_cover(title="Test", subtitle="Sub")
        assert "icon" in html.lower() or "svg" in html.lower()

    def test_carousel_cover_accepts_tags(self) -> None:
        from brain_nexus.media.render.compositor.templates import carousel_cover
        html = carousel_cover(title="Test", tags=["SIP", "Mutual Funds", "Investing"])
        assert "SIP" in html
        assert "tag" in html
