# Creative Quality Rejection Report

Date: 2026-12-23 · Mission 40 corrective · Branch: `development/dec21-home`

## Status: RESOLVED (all 11 defects fixed in `d8782a9`)

## Summary

Operator rejected benchmark artifacts from Mission 40 Phase E (commit `3bed7da`)
based on 11 specific defects identified in the financial visualization and creative
output. All defects have been fixed and verified.

## Rejected Artifacts

| Artifact | Template | Defect IDs | Severity |
|---|---|---|---|
| Infographic | `data_infographic` | D1, D2, D9, D10 | Critical |
| Editorial | `editorial_news` | D3, D6, D7 | High |
| Carousel Cover | `carousel_cover` | D4 | High |
| Carousel Data | `carousel_data` | D1, D5 | Critical |
| Steps | `step_explanation` | D11 | Medium |
| All financial | — | D8 | Critical |

## Defect Catalogue

### D1: Currency inconsistency (`$` instead of `₹`) — FIXED
- **Root cause**: `charts.py:_fmt()` hardcoded `$` symbol
- **Fix**: Added `currency` and `locale` parameters, defaults to `₹`/`IN`
- **Indian locale**: lakhs (L) and crores (Cr) instead of K/M

### D2: Fabricated data attribution — FIXED
- **Root cause**: One-off benchmark script injected "HDFC Bank target", "Sensex",
  "Inside Edge Research" — none exist in production `TOPIC_BANK`
- **Fix**: All benchmarks use clean topics from `samples.py:TOPIC_BANK`
- **Guard**: `FABRICATED_SOURCE_RE` pattern in `quality_rubric.py`

### D3: Empty right panel (editorial) — FIXED
- **Root cause**: 68%/32% split layout with decorative-only right panel
- **Fix**: Full-width layout with accent sidebar, `key_points` grid, `chart_svg` area

### D4: Basic text-only carousel cover — FIXED
- **Root cause**: No visual elements beyond text
- **Fix**: SVG icon, `tags` pills, grid background pattern, blur glow effects

### D5: Bar chart `$` currency — FIXED
- **Root cause**: Same as D1
- **Fix**: `bar_chart()` accepts `currency`/`locale` kwargs

### D6: No key points visualization — FIXED
- **Fix**: Added `key_points: list[str]` with 2×2 card grid

### D7: No chart in editorial — FIXED
- **Fix**: Added `chart_svg: str` for inline SVG chart embedding

### D8: No typed financial data specification — FIXED
- **Fix**: `FinancialVizSpec` model with `Currency` enum, `validate_currency_consistency()`,
  `validate_attribution()`

### D9: Fabricated sources not blocked — FIXED
- **Fix**: `financial_accuracy()` function with HOLD condition
- **Pattern**: `FABRICATED_SOURCE_RE` matches known fabrication patterns

### D10: No hard HOLD for financial integrity violations — FIXED
- **Fix**: `hold: bool = False` on `OutputQuality`; set by `financial_accuracy`

### D11: Bottom whitespace in steps — FIXED
- **Fix**: `flex: 1` per step card instead of `space-evenly`

## Corrected Artifacts (verified visually)

| File | Size | Key Verification |
|---|---|---|
| editorial_corrected.png | 77,353 B | Full-width, key_points grid, ₹ chart |
| infographic_corrected.png | 133,337 B | ₹ currency, lakhs formatting |
| steps_corrected.png | 94,710 B | Flex cards filling space |
| thumbnail_corrected.png | 345,341 B | Geometric elements, clean layout |
| carousel_cover_corrected.png | 412,982 B | SVG icon, tags, grid pattern |
| carousel_content_corrected.png | 194,726 B | Slide 02/05 with explanation |
| carousel_data_corrected.png | 33,278 B | ₹ bar chart, lakhs |
| carousel_takeaway_corrected.png | 339,930 B | Checklist with CTA |

Stored in `.local/m40/benchmark-corrected/` (not in git).

## Test Evidence

20+ test cases in `test_m40_financial_integrity.py`:
- `TestCurrencyFormatting`: 8 tests
- `TestFinancialVizSpec`: 7 tests
- `TestFabricatedAttribution`: 9 parametrized tests
- `TestQualityRubricHold`: 3 tests
- `TestTemplateDefects`: 5 tests

## Prevention Measures

1. **FinancialVizSpec** enforces currency consistency at the data layer
2. **FABRICATED_SOURCE_RE** blocks known fabrication patterns
3. **Quality rubric HOLD** prevents output with financial integrity violations
4. **TOPIC_BANK** contains only clean educational content
5. **Synthetic labelling** on all sandbox content

## Layered Creative System (Part 4)

Additionally implemented to prevent future quality issues:

| Component | File | Purpose |
|---|---|---|
| `CreativeBrief` | `composer/creative_brief.py` | Research-driven creative direction |
| `ArtDirection` | `composer/art_direction.py` | Structured visual planning |
| `HeroVisualSpec` | `composer/art_direction.py` | Hero image specification |
| `MockImageGenerator` | `composer/image_generation.py` | Integration readiness for DALL-E |
| `sandbox_brief()` | `composer/creative_brief.py` | Pre-built sandbox test brief |

The pipeline: `Intelligence Hub → CreativeBrief → ArtDirection → Compositor → Render`
ensures content is informed by research data with consistent visual direction.
