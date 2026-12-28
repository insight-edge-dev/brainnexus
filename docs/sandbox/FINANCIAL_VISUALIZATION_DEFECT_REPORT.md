# Financial Visualization Defect Report

Mission 40 · 2026-12-23 · Sandbox · Pre-T00

## Summary

Operator review of the Mission 40 benchmark artifacts identified 11 critical creative output defects. This report documents each defect, its root cause, the implemented fix, and the regression test that prevents recurrence.

## Defect Registry

### D1: Currency Inconsistency (INR metrics / USD chart axes)

- **Severity:** CRITICAL — data integrity failure
- **Artifact:** `benchmark-final/static_02_infographic.png`
- **Description:** The infographic template displays summary metrics in ₹ (₹24L, ₹99.9L) but the chart Y-axis labels show $ ($106K, $96K, $34K). The viewer sees two currencies for the same calculation.
- **Root cause:** `charts.py:_fmt()` hardcoded `$` as the currency symbol. No currency parameter was threaded from the template caller to the chart generator.
- **Fix:** `_fmt()` now accepts `currency` and `locale` parameters, defaulting to `₹`/`IN`. Both `compound_growth_chart()` and `bar_chart()` accept and forward these parameters. INR locale uses lakhs/crores formatting.
- **Regression test:** `test_m40_financial_integrity::TestCurrencyFormatting`

### D2: Fabricated Source Attribution

- **Severity:** CRITICAL — credibility and compliance failure
- **Artifacts:** `static_01_editorial.png`, `static_02_infographic.png`
- **Description:** Content references "HDFC Bank posting record gains", "Infosys", "Inside Edge Research" and "analysts recommend" without any evidence backing. These name real entities and imply real data.
- **Root cause:** Benchmark generation script used fabricated sample content with real entity names instead of TOPIC_BANK synthetic educational content.
- **Fix:** (1) `financial_accuracy()` detector in quality_rubric.py catches references to real entities without evidence. (2) `FinancialVizSpec.validate_attribution()` validates every data point has evidence or is marked synthetic. (3) Benchmark generator now uses only TOPIC_BANK synthetic content.
- **Regression test:** `test_m40_financial_integrity::TestFabricatedAttribution`

### D3: Excessive Empty Space (Editorial Right Panel)

- **Severity:** HIGH — unprofessional layout
- **Artifact:** `static_01_editorial.png`
- **Description:** The editorial template dedicates 32% of width to a dark right panel containing only three faint decorative circles and a rotated label. This wastes visual real estate.
- **Root cause:** Template was designed with a magazine-style split layout but the right panel had no content.
- **Fix:** Redesigned to full-width layout with 8px accent sidebar gradient. Added `key_points` grid (2×2 cards with accent left border) and optional `chart_svg` area to fill space professionally.
- **Regression test:** `test_m40_financial_integrity::TestTemplateDefects::test_editorial_no_right_panel`

### D4: Basic Text Cards (Carousel Cover)

- **Severity:** HIGH — below commercial quality
- **Artifact:** `carousel_01_cover.png`
- **Description:** Carousel cover slide is entirely text ("5 Stocks to Watch This Quarter") on a gradient background with no visual content.
- **Root cause:** Template had no visual elements beyond background decorative shapes.
- **Fix:** Added SVG icon element (geometric concentric shapes), `tags` parameter for topic pills, grid background pattern for visual texture, blur-gradient glow effects.
- **Regression test:** `test_m40_financial_integrity::TestTemplateDefects::test_carousel_cover_has_visual_elements`

### D5: Unverified Non-Synthetic Data Points

- **Severity:** CRITICAL — evidence integrity failure
- **Description:** A `FinancialDataPoint` that claims `synthetic=False` but provides no `source_evidence_id` creates an evidence gap — the system would present unverified data as fact.
- **Fix:** `FinancialVizSpec.validate_attribution()` flags any data point where `synthetic=False` and `source_evidence_id=None`. This is a hard HOLD condition in the quality rubric.
- **Regression test:** `test_m40_financial_integrity::TestFinancialVizSpec::test_attribution_fail_no_evidence`

### D6: `_fmt()` Default Currency

- **Severity:** MEDIUM — INR is the primary market
- **Fix:** Changed default from `$` to `₹` with `locale="IN"` for lakhs/crores formatting.
- **Regression test:** `test_m40_financial_integrity::TestCurrencyFormatting::test_fmt_defaults_to_inr`

### D7: Currency Consistency Validation

- **Severity:** HIGH — prevents mixed-currency output
- **Fix:** `FinancialVizSpec.validate_currency_consistency()` compares each data point's currency against the spec's declared currency. Absolute-value mismatches are flagged.
- **Regression test:** `test_m40_financial_integrity::TestFinancialVizSpec::test_currency_consistency_fail_mixed`

### D8: Verified+Synthetic Contradiction

- **Severity:** MEDIUM — data integrity
- **Fix:** `validate_attribution()` catches data points that are both `synthetic=True` and `verified=True`, which is a logical contradiction.
- **Regression test:** `test_m40_financial_integrity::TestFinancialVizSpec::test_attribution_fail_verified_and_synthetic`

### D9: Quality Rubric Fabricated Source Detection

- **Severity:** CRITICAL — runtime safety
- **Fix:** `financial_accuracy()` function uses regex to detect references to real financial entities (HDFC Bank target, NSE sector data, analyst recommendations, broker reports). Score 1 triggers hard HOLD.
- **Regression test:** `test_m40_financial_integrity::TestFabricatedAttribution::test_fabricated_source_hold`

### D10: Quality Rubric Hard HOLD Flag

- **Severity:** CRITICAL — gate enforcement
- **Fix:** `OutputQuality` dataclass now carries a `hold: bool` field. `assess_output()` sets `hold=True` when `financial_accuracy` scores 1.
- **Regression test:** `test_m40_financial_integrity::TestQualityRubricHold`

### D11: Step Explanation Bottom Whitespace

- **Severity:** MEDIUM — wasted space
- **Artifact:** `static_03_steps.png`
- **Fix:** Step cards now use `flex: 1` to fill available vertical space. Gaps are consistent via `margin-bottom` instead of `space-evenly`.
- **Regression test:** Visual inspection of re-generated benchmark.

## Typed Financial Visualization Specification

New module: `media/render/compositor/financial_spec.py`

Every financial data point in a visual now carries typed metadata:
- `currency`: Currency enum (INR, USD, EUR, GBP)
- `unit`: MetricUnit (absolute, percentage, ratio, months, years, multiple)
- `source_evidence_id`: Optional evidence ledger reference
- `observation_timestamp`: When the data was observed
- `calculation_method`: CalculationMethod (observed, calculated, projected, hypothetical, illustrative)
- `calculation_assumptions`: Free-text assumptions
- `synthetic`: Whether the data is synthetic
- `verified`: Whether independently verified

## Impact

- **Files changed:** 5 (charts.py, templates.py, quality_rubric.py, financial_spec.py [new], __init__.py)
- **Tests added:** 1 file, 5 test classes, 20+ test cases
- **Hard HOLD conditions:** Financial accuracy failures now prevent output from proceeding
- **Currency default:** Changed from USD to INR across all chart generators
