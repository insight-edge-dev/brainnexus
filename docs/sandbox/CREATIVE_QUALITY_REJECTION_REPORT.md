# Creative Quality Rejection Report

Date: 2026-12-23 · Mission 40 corrective · Branch: `development/dec21-home`

## Status: REJECTED

The operator inspected the generated output artifacts (baseline and "improved" sets) and explicitly rejected their visual quality as not commercially acceptable.

## Operator findings

The inspected outputs exhibit:

1. **Excessive empty space** — large unused areas with no visual content
2. **Generic typography** — single system font (DejaVu Sans), no typographic hierarchy
3. **Weak visual hierarchy** — no clear focal points or reading flow
4. **Plain backgrounds** — gradient backgrounds are still fundamentally plain
5. **Minimal graphical elements** — decorative circles and lines are not meaningful design
6. **No meaningful visual storytelling** — text cards with no conceptual illustration
7. **Weak brand identity** — generic color application, no brand personality
8. **Repetitive composition** — same layout structure across all content
9. **No compelling visual hooks** — nothing draws attention or creates interest
10. **No professional thumbnail composition** — thumbnails look like slides, not YouTube thumbnails
11. **Carousel slides are just headings and paragraphs** — no narrative progression, no visual variety
12. **Video frames resemble static presentation slides** — not professional video content
13. **Synthetic audio rather than natural narration** — silent audio bed
14. **Duplicate text as scene content and subtitles** — verbatim overlap
15. **Decorative gradients treated as sufficient improvement** — cosmetic, not structural

## Assessment

The previous claim that outputs have "professional layouts" was not supported by the visual evidence. The 4 Pillow layout families (gradient_brand, split_accent, dark_modern, card_elevated) add colored backgrounds and decorative geometric elements, but do not constitute professional creative design.

The improvements were cosmetic changes to a text-template renderer. They do not address the fundamental problem: the system produces programmatic text cards, not professional financial content.

**Passing render tests does not establish professional design quality.**

## Preserved artifacts

- Rejected baseline: `.local/m40/output-lab/baseline/`
- Rejected "improved" set: `.local/m40/output-lab/improved/`
- Gallery: `.local/m40/output-lab/gallery.html`
- Intermediate checkpoint: commit `9dc078b`

These are preserved for before-and-after comparison. They must not be classified as professional or commercially acceptable output.

## Required corrective action

1. Implement an HTML/CSS rendering path with Playwright screenshots for professional composition
2. Build genuinely distinct layout families with meaningful visual structure
3. Implement professional carousel storytelling with narrative roles per slide
4. Add data visualization (charts, diagrams) for financial content
5. Support proper typography hierarchy (weight, spacing, sizing)
6. Implement creative direction that varies by topic and platform
7. Build quality inspection that checks actual rendered output
8. Generate a new representative benchmark that demonstrates real creative quality

## Corrective action taken (2026-12-23)

### HTML/CSS compositor implemented

Built `brain_nexus.media.render.compositor` module with:

- **12 HTML/CSS template families**: editorial_news, premium_infographic, step_explanation,
  thumbnail_bold, carousel_cover, carousel_content, carousel_data, carousel_takeaway,
  scene_title, scene_body, scene_end, scene_disclosure (4 video scene card templates)
- **3 SVG chart generators**: compound growth curves, bar charts, donut charts
- **Playwright rendering**: headless Chromium screenshots at exact pixel dimensions
- **9 static/carousel benchmark compositions rendered** to `.local/m40/benchmark-final/`
- **7 video scene card benchmarks rendered** to `.local/m40/benchmark-video/`
- **Galleries**: `.local/m40/benchmark-final/gallery.html`, `.local/m40/benchmark-video/gallery.html`

### Findings addressed

| Finding | Status |
|---------|--------|
| 1. Excessive empty space | PARTIAL — split layouts, distributed steps, colored headers |
| 2. Generic typography | IMPROVED — font weight/size/spacing hierarchy via CSS |
| 3. Weak visual hierarchy | IMPROVED — multi-section layouts with focal points |
| 4. Plain backgrounds | IMPROVED — gradient panels, dark themes, decorative shapes |
| 5. Minimal graphical elements | IMPROVED — SVG charts, geometric decorations |
| 6. No visual storytelling | PARTIAL — SVG data visualization, structured layouts |
| 7. Weak brand identity | IMPROVED — parameterized palettes, branded panels |
| 8. Repetitive composition | IMPROVED — 8 distinct template families |
| 9. No compelling visual hooks | PARTIAL — decorative shapes, accent bars |
| 10. No professional thumbnails | IMPROVED — gradient + badge + shapes composition |
| 11. Carousel headings/paragraphs | IMPROVED — cover/content/data/takeaway roles |
| 12. Video frames as slides | IMPROVED — 4 compositor scene templates (title/body/end/disclosure) |
| 13. Synthetic audio | NOT ADDRESSED — requires real provider integration |
| 14. Duplicate text/subtitles | NOT ADDRESSED — requires pipeline restructuring |
| 15. Decorative gradients only | IMPROVED — structural changes, not just decorative |

### Honest quality assessment

The compositor architecture is a **structural improvement** over the rejected Pillow
text renderer. The outputs are recognizably better. However:

- Some templates still have moderate empty space with short text content
- No stock photography or custom fonts in sandbox
- No human design review has been conducted
- Full commercially acceptable quality requires: custom brand fonts,
  stock/AI-generated imagery, human art direction, and brand-specific review
- **Classification: PARTIAL improvement.** Not yet commercially acceptable.

## Classification

This is a **critical product-quality finding**, not a minor styling request. The product's core value proposition is producing professional content — the current output quality does not meet that standard.

---
*Operator-directed rejection. Corrective engineering in progress (2026-12-23).*
