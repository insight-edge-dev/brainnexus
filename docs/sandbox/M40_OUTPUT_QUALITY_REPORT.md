# Mission 40 — Output Quality Report

Generated: 2026-12-23 · Branch: `development/dec21-home` · Synthetic only · Sandbox, pre-T00

## Executive summary

Mission 40 Lane C added 4 professional layout families to the image rendering pipeline (`gradient_brand`, `split_accent`, `dark_modern`, `card_elevated`), wired them through the demo package system, and regenerated all 6 content types. The result is a dramatic visual upgrade for WhatsApp cards, video thumbnails, and video scene cards (title/end screens), while maintaining identical file structure, metadata integrity, and pipeline compliance.

## Baseline vs improved comparison

| Content type | File | Baseline | Improved | Delta | Visual change |
|---|---|---|---|---|---|
| **whatsapp** | static_creative.png | 40,750 B | 64,383 B | +58.0% | White bg → blue gradient + amber bar + corner circle |
| **shorts** | thumbnail_9x16.jpg | 110,007 B | 99,829 B | -9.3% | White bg → dark navy + amber accent line + corner dot |
| **shorts** | poster.png | 185,124 B | 216,359 B | +16.9% | Scene cards use professional layouts for title/end |
| **shorts** | video.mp4 | 591,511 B | 625,762 B | +5.8% | Professional title/end cards in video |
| **longform** | thumbnail_16x9.jpg | 52,966 B | 72,927 B | +37.7% | White bg → blue gradient + amber bar + corner circle |
| **longform** | poster.png | 152,281 B | 176,208 B | +15.7% | Scene cards use professional layouts |
| **longform** | video.mp4 | 2,048,205 B | 2,093,137 B | +2.2% | Professional title/end cards in video |
| **static** | slide_1.png | 68,709 B | 68,709 B | 0% | Unchanged (W10 design path) |
| **carousel** | 5 slides + contact sheet | identical | identical | 0% | Unchanged (W10 design path) |
| **presenter** | script + captions | identical | identical | 0% | Unchanged (mock request) |

**Files changed**: 12 of 38 · **Files unchanged**: 26 of 38 · **Total size**: 21.58 MB → 21.75 MB (+0.8%)

## Layout families added

| Layout | Background | Decorations | Text | Best for |
|---|---|---|---|---|
| `gradient_brand` | Primary→secondary gradient | Amber top bar, translucent corner circle | White on dark | WhatsApp cards, 16:9 thumbnails, video title cards |
| `split_accent` | Top 38% primary, bottom white | Amber right stripe | White headline on dark, dark body on white | Infographic-style posts |
| `dark_modern` | Solid dark navy (#1A1A2E) | Amber accent line, corner dot | White on dark | 9:16 thumbnails, Shorts |
| `card_elevated` | Subtle gray gradient | White card with shadow | Dark on white card | Formal/corporate content |

## Technical implementation

### Files modified
- `apps/backend/src/brain_nexus/media/render/image.py` — Added `PROFESSIONAL_LAYOUTS` dict, `_hex_to_rgb()`, `_lerp_color()`, `_draw_gradient_fast()`, `_draw_decorations()`, `_apply_professional_bg()`. Modified `_bands()`, `static_creative()`, `thumbnail()`, `scene_card()` to accept `layout_name`.
- `apps/backend/src/brain_nexus/media/render/pipelines.py` — Added `layout_name` parameter to `render_static_creative()`, `render_thumbnail()`, `render_thumbnail_from_cover()`.
- `apps/backend/src/brain_nexus/media/render/production.py` — Added `layout_name` parameter to `render_w06_static()`.
- `apps/backend/src/brain_nexus/media/render/demo_packages.py` — WhatsApp uses `gradient_brand`, shorts thumbnail uses `dark_modern`, longform thumbnail uses `gradient_brand`.

### Design decisions
1. **Backward compatible**: `layout_name=None` preserves existing behavior (white/plain background).
2. **Contrast check**: Returns `contrast_ok=False` for professional backgrounds by design — the system cannot verify text contrast over a gradient image.
3. **numpy acceleration**: Gradient rendering uses numpy when available (falls back to vertical band approximation).
4. **Palette-driven**: All layouts use the brand palette from `skills_creative.SANDBOX_STYLE` — colors update automatically when the brand palette changes.

## Compositor upgrade (Lane D — video scene cards)

Lane D replaced Pillow text-on-white video scene cards with HTML/CSS compositor templates rendered via Playwright. 12 professional template families now cover all static, carousel, and video content.

### Compositor video scene benchmarks

| Scene | Aspect | File size | Visual quality |
|---|---|---|---|
| scene_title | 9:16 | 654 KB | Dark gradient, decorative circles/grid, centered title with accent bar |
| scene_title | 16:9 | 697 KB | Same family, landscape adaptation |
| scene_body | 9:16 | 410 KB | Glass-morphism card, left accent bar, info icon |
| scene_body | 16:9 | 474 KB | Same family, landscape adaptation |
| scene_end | 9:16 | 712 KB | Concentric rings, branded check icon in accent circle |
| scene_disclosure | 9:16 | 28 KB | Dark with shield icon, "IMPORTANT DISCLOSURE" label |
| scene_disclosure | 16:9 | 25 KB | Same family, landscape adaptation |

**Visual quality**: Dramatic improvement over Pillow text-on-white. Professional dark gradients, geometric decorations, glass-morphism effects, and SVG icons. Output sizes (25-712 KB) indicate rich visual content vs baseline Pillow cards (~5-15 KB text-only).

### Content quality scoring (Lane I)

Added `assess_output()` to `quality_rubric.py` — deterministic multi-dimension scoring:

| Dimension | Max | What it checks |
|---|---|---|
| brand_voice | 5 | Informal register markers (slang, emoji, punctuation) |
| clarity | 5 | Sentence length distribution |
| source_attribution | 5 | Presence of data source citation |
| disclaimer | 5 | Financial disclaimer for regulated content |
| completeness | 5 | Headline + body + footer + visual elements |
| visual_quality | 5 | File size bounds, dimension minimums, renderer type |
| personalised_advice | 5 | Claim gate (financial advice prohibition) |

Compositor-rendered content scores higher on `visual_quality` (renderer="compositor" vs "pillow" penalty).

## Quality assessment

### Improved areas
- Professional visual appearance for WhatsApp channel cards
- Video thumbnails look like real YouTube thumbnails (gradient backgrounds, decorative elements)
- Title/end cards in video have brand-consistent styling via HTML/CSS compositor
- Distinct visual identity per content format (gradient for formal, dark for Shorts)
- Video scene cards: dark gradient backgrounds, glass-morphism, decorative geometry, SVG icons
- Deterministic quality scoring with compositor awareness

### Unchanged areas (not in scope for Lane C)
- Static post and carousel go through the W10 creative design pipeline — they use the concept/deck/design agent chain rather than direct layout rendering. Future improvement: integrate professional layouts into the W10 path.
- Presenter segment remains a mock request (no avatar provider).
- Audio remains synthetic bed (no TTS provider).

### Known limitations
- Contrast check (`contrast_ok`) is false for all professional layout renders — by design, since contrast cannot be verified over a generated gradient background.
- 12 template families (8 static/carousel + 4 video scene) — additional layouts possible.
- Font is the bundled system font only — no custom brand fonts in sandbox.
- No imagery/photography — all backgrounds are geometric/gradient only (no provider calls).
- Video scene compositor requires Playwright; falls back to Pillow when unavailable.

## Pipeline compliance

| Check | Result |
|---|---|
| Provider requests sent | 0 |
| Network calls | 0 |
| All files synthetic | Yes |
| Publish status | BLOCKED |
| Evidence effect | NONE |
| SHA256 verification | All files pass |
| File structure | Identical to baseline |
| Metadata integrity | All metadata.json and package.json valid |

## Deliverable count

38 files across 6 content types:
- 1 WhatsApp card (PNG) + message text
- 1 Shorts MP4 + thumbnail + poster + preview + SRT + VTT + audio + metadata
- 1 Longform MP4 + thumbnail + poster + preview + SRT + VTT + audio + metadata
- 1 Static post (PNG) + caption
- 5 Carousel slides (PNG) + contact sheet + manifest + caption
- 1 Presenter script + SRT + VTT + request JSON

---
*Synthetic content only. Not client output. Not brand approved. SANDBOX LAYOUT markers present on all images.*
