# M40 Section 7 — Creative Output Validation Benchmark

**Date**: 2026-12-23  
**Branch**: `development/dec21-home`  
**Commit**: `55d1c5d`  
**Classification**: SANDBOX / PRE-T00 / SYNTHETIC ONLY

---

## 1. Compositor Template Registry — 12/12 PASS

All 12 template families render valid HTML with mandatory sandbox watermark:

| Template | Bytes | valid_html | watermark |
|---|---|---|---|
| editorial_news | 3,031 | ✓ | ✓ |
| premium_infographic | 3,212 | ✓ | ✓ |
| step_explanation | 4,882 | ✓ | ✓ |
| thumbnail_bold | 2,657 | ✓ | ✓ |
| carousel_cover | 4,250 | ✓ | ✓ |
| carousel_content | 3,431 | ✓ | ✓ |
| carousel_data | 3,206 | ✓ | ✓ |
| carousel_takeaway | 2,692 | ✓ | ✓ |
| scene_title | 2,842 | ✓ | ✓ |
| scene_body | 2,450 | ✓ | ✓ |
| scene_end | 2,744 | ✓ | ✓ |
| scene_disclosure | 2,214 | ✓ | ✓ |

Chart helpers validated:
- `compound_growth_chart`: 4,205 bytes SVG (valid)
- `bar_chart`: 982 bytes SVG (valid)

## 2. Quality Rubric Assessment — 4 Test Cases

### Good financial post (72%, no hold)
- brand_voice=4, clarity=4, source_attribution=4, disclaimer=4, completeness=2
- **Result**: Passes all checks. Completeness=2 (no visual element), which is correct for text-only.

### Informal tone — expect low score (60%, no hold)
- brand_voice=1, clarity=4, source_attribution=2, disclaimer=4, completeness=2, personalised_advice=4, financial_accuracy=4
- **Result**: brand_voice=1 correctly flags slang/emoji markers (hodl, stonks, insane gains, lmao, bruh, repeated punctuation). Routes to human for brand-voice review.

### Missing disclaimer + fabricated sources — expect hold (57%, HOLD=true)
- brand_voice=4, clarity=4, source_attribution=4, disclaimer=1, completeness=2, personalised_advice=4, financial_accuracy=1
- **Result**: HOLD triggered. financial_accuracy=1 detects fabricated source attribution ("HDFC Bank target", "analyst target", "broker report", "internal research"). disclaimer=1 flags missing financial disclaimer.

### Clean non-financial (72%, no hold)
- brand_voice=4, clarity=4, source_attribution=4, disclaimer=4, completeness=2
- **Result**: All checks pass. Financial dimensions skipped (non-financial content).

## 3. Existing Benchmark Render Catalog

| Directory | Files | PNG | Total Size |
|---|---|---|---|
| benchmark-corrected | 17 | 8 | 1.6 MB |
| benchmark-creative-pipeline | 10 | 5 | 0.8 MB |
| benchmark-final | 20 | 9 | 2.2 MB |
| benchmark-phase-e | 23 | 0 | 0.1 MB |
| benchmark-video | 9 | 7 | 2.9 MB |
| compositor-benchmark | 20 | 10 | 2.0 MB |
| compositor-benchmark-v2 | 18 | 9 | 2.0 MB |
| compositor-benchmark-v3 | 8 | 4 | 0.8 MB |
| compositor-test | 2 | 1 | 0.1 MB |
| output-lab | 11 | 5 | 0.5 MB |
| **TOTAL** | **138** | **58** | **12.9 MB** |

Topics covered across benchmarks: compound interest, emergency fund, power of starting early, risk vs return, rupee cost averaging (5 financial literacy topics with full carousel + static + video scene output).

## 4. Quality Gates Validated

- **Sandbox watermark**: Mandatory on every template output (SANDBOX · NOT BRAND APPROVED · SYNTHETIC)
- **Brand voice**: Informal register detection (slang lexicon, emoji, shouted words, repeated punctuation)
- **Clarity**: Sentence length analysis (average and longest)
- **Source attribution**: Requires cited data sources
- **Financial disclaimer**: Required for financial content; HOLD when missing
- **Financial accuracy**: Fabricated source detection (analyst targets, broker reports); HOLD when found
- **Personalised advice**: Re-exported from claim_gate; blocks personalised investment advice
- **Visual quality**: Image size, dimension checks, renderer classification
- **Content completeness**: Headline, body, footer, visual element presence

## 4a. Closure verification corrections (2026-12-23)

- The catalogue in §3 listed only top-level files. `benchmark-phase-e/` actually holds 21 deliverable folders plus a `_store/` (≈79 MB), including **6 MP4s** (3 videos + 3 previews: 1 long-form 72 s, 2 Shorts 17–18 s) and 3 WAVs. `output-lab/` holds 8 more MP4s (baseline experiments).
- **Audio is a placeholder, not narration**: every video package records `voiceover.placeholder = true`, `voice_generated = false`; the WAVs have near-identical loudness regardless of length.
- **Render QA fails on 8 of 15 packages** (`failing: [render_qa]`, bundle status `RENDERED_WITH_ISSUES`): the long-form, both Shorts and 4 of 5 WhatsApp packages; those packages are `complete = false`.
- Videos are text-card slideshows (compositor scene cards + burned-in captions that repeat the headline); no motion graphics, no presenter, no B-roll. No video was rendered from the newest scene-card templates in `benchmark-video/` (stills only).
- No real image-generation provider was used anywhere: every image is a compositor (HTML/CSS) or Pillow render.

## 5. Limitations

- Quality rubric is deterministic/lexical only — not an LLM judge. Clean scores are not evidence of good tone (documented in module docstring).
- Compositor renders use system fonts (Segoe UI / Noto Sans); font availability varies by host.
- All benchmark renders are synthetic sandbox outputs, never brand-approved.
- No real Playwright screenshot rendering validated in this section (prior M40 phases rendered the 58 PNGs).
