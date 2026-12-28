# Creative Engine Architecture

**Status**: IMPLEMENTED (sandbox, pre-T00)
**Mission**: 40 — corrective response to quality rejection
**Date**: 2026-12-23

## Problem

The operator rejected the visual quality of all generated output artifacts
(static posts, carousels, thumbnails, video frames). The Pillow-based text renderer
produced basic programmatic text cards, not professional financial content.

See `CREATIVE_QUALITY_REJECTION_REPORT.md` for the 15 specific rejection findings.

## Architecture

### Rendering pipeline

```
Content data → Template selection → HTML/CSS composition → Inline SVG charts
→ Playwright (headless Chromium) → PNG screenshot at exact pixel dimensions
```

### Module structure

```
brain_nexus/media/render/compositor/
├── __init__.py          # Public API: compose_creative, render_html_to_image
├── templates.py         # 8 HTML/CSS template families
├── charts.py            # 3 SVG chart generators
├── renderer.py          # Playwright screenshot wrapper (Node.js subprocess)
└── screenshot.js        # Node.js script: Chromium → viewport screenshot
```

### Template families

| Template | Use case | Dimensions | Visual style |
|----------|----------|------------|--------------|
| `editorial_news` | Financial news/analysis | 1080×1080 | Two-column split: content + dark branded panel |
| `premium_infographic` | Data-driven content | 1080×1080 | Dark theme, metric cards, SVG chart |
| `step_explanation` | Educational how-to | 1080×1350 | Colored header, distributed step cards |
| `thumbnail_bold` | YouTube thumbnails | 1280×720 | Gradient background, badge, decorative shapes |
| `carousel_cover` | Carousel opening | 1080×1080 | Dark gradient, geometric decorations, dots |
| `carousel_content` | Carousel body slide | 1080×1080 | Colored header band, body card with accent bar |
| `carousel_data` | Carousel chart slide | 1080×1080 | Heading + inline SVG chart + caption |
| `carousel_takeaway` | Carousel closing/CTA | 1080×1080 | Dark theme, checklist items, CTA button |

### SVG chart generators

| Function | Output |
|----------|--------|
| `compound_growth_chart(principal, rate, years)` | Line chart: compound vs simple interest curves with area fill |
| `bar_chart(labels, values)` | Horizontal bar chart with value labels |
| `donut_chart(labels, values)` | Donut/ring chart with legend |

### Design principles

1. **Standalone HTML**: Each template produces a complete page with inline CSS.
   No external stylesheets, images, or JavaScript. System fonts only.
2. **Frame-filling composition**: Templates are designed to fill the target
   dimensions without excessive empty space. Visual elements (gradient panels,
   decorative shapes, metric cards) occupy areas that text alone cannot fill.
3. **Brand-parameterized**: All templates accept a `palette` dict with `primary`
   and `accent` colors. Default palette is provided for each.
4. **Sandbox watermark**: Every template includes a fixed-position watermark:
   `SANDBOX · NOT BRAND APPROVED · SYNTHETIC`.
5. **SVG data visualization**: Charts are generated as inline SVG, embedded
   directly in the HTML. No raster images, no external chart libraries.

### Rendering mechanics

The `renderer.py` module spawns a Node.js subprocess running `screenshot.js`.
The JS script uses Playwright's Chromium browser to:

1. Launch headless Chromium
2. Set viewport to exact target dimensions (e.g. 1080×1080)
3. Navigate to the HTML file via `file://` protocol
4. Wait for network idle (all resources loaded)
5. Take a full-page screenshot as PNG or JPEG

Node.js finds the `playwright` package via `NODE_PATH` pointing to
`apps/frontend/node_modules/` where Playwright 1.66.1 is installed.

### Integration points

- `compose_creative(template_name, **kwargs)` → HTML string
- `render_html_to_image(html, width, height)` → PNG bytes
- `playwright_available()` → bool (checks Node.js + Playwright presence)
- Existing pipeline: `pipelines.render_static_creative()` can call compositor
  for professional layouts, falling back to Pillow when Playwright unavailable.

### Limitations (sandbox)

- No custom fonts (system fonts only; brand fonts would require font files)
- No stock photography (all visual interest from CSS gradients, shapes, SVG)
- No real-time data (all content is template parameters)
- Playwright startup adds ~2s per render (acceptable for content production)
- No animation/motion (static screenshots only; video frames use FFmpeg)
