# Mission 40 — Baseline Output Review

> Generated 2026-12-23. AI-run, sandbox, pre-T00. All content is synthetic.

## Summary

The existing demo package system (`brain_nexus.media.render.demo_packages`) successfully generates 6 content types with real local rendering (Pillow images, FFmpeg video assembly). Zero provider requests, zero network calls. All files are deterministically reproducible.

## Generated outputs

| Type | Files | Key file | Size | Technical |
|---|---|---|---|---|
| WhatsApp | 1 PNG + message.txt | whatsapp_static_creative.png | 39.8 KB | 1080x1080, correct |
| Static | 1 PNG + caption.txt | static_slide_1.png | 67.1 KB | 1080x1080, correct |
| Carousel | 5 PNGs + contact sheet + manifest | carousel_slide_1..5.png | ~65 KB each | 1080x1080, numbered |
| Shorts | MP4 + SRT + VTT + thumbnail + audio + poster | shorts_video.mp4 | 577.6 KB | 1080x1920, H.264 High, 30fps, 17.2s, AAC |
| Longform | MP4 + SRT + VTT + thumbnail + audio + poster + metadata | longform_video.mp4 | 2.0 MB | 1920x1080, H.264 High, 30fps, 72s, AAC |
| Presenter | SRT + VTT + script + request JSON | (captions only; video is mock) | — | No real avatar video |

## Quality findings

### Images (static, WhatsApp, carousel, thumbnails)

**Strengths:**
- Correct dimensions for all platforms
- WCAG contrast ratio passes (dark blue on white ≥ 4.5:1)
- Text fits within safe areas (no clipping)
- Disclaimer present on every image
- "SANDBOX LAYOUT" label clearly identifies synthetic content
- Carousel has correct slide numbering (1/5 through 5/5)
- Contact sheet shows all slides at a glance

**Deficiencies — Priority improvements:**
1. **No background visual interest** — plain white fills. No gradients, patterns, or color blocks. Looks like a wireframe, not commercial content.
2. **No brand personality** — only the sandbox palette (dark blue + amber accent). No concept of brand identity expression.
3. **Empty space** — large blank areas between body and footer. The body text occupies ~20% of available space.
4. **Single layout family** — every content type uses the same headline/body/footer band structure. No layout diversity.
5. **No supporting graphics** — no icons, shapes, data visualizations, or visual metaphors.
6. **Thumbnail is content-free** — just the title centered on white. No visual hook for viewers.
7. **No slide-to-slide visual progression** in carousels — each slide looks independent.

### Videos

**Strengths:**
- Correct aspect ratios (9:16 Shorts, 16:9 longform)
- Valid H.264 High profile with AAC audio
- Subtitle SRT and WebVTT sidecars generated
- Poster frame and low-res preview generated
- Audio stream present (synthetic WAV, not real narration)
- faststart flag for progressive playback

**Deficiencies:**
1. **Scene stills are the same plain text cards** — the video is a slideshow of text-on-white images
2. **No motion** — static scene cards with no zoom, pan, or transitions
3. **Synthetic audio** — placeholder WAV, not real narration (expected; ElevenLabs mock)
4. **No presenter footage** — HeyGen mock, no avatar (expected; documented)

### Text content

**Strengths:**
- Factually conservative (compound interest is well-established)
- Appropriate disclaimers ("Not financial advice. Trading involves risk of loss.")
- Language quality acceptable
- No unsupported financial promises

**Deficiencies:**
1. **Single topic only** — everything is about compound interest
2. **Very brief content** — body text is 1-2 sentences
3. **No Hindi content** — only English

## Prioritized improvement plan

1. **Professional layout families** (Lane C) — gradient/solid backgrounds, visual zones, typography scale
2. **Multiple topics** — representative financial education topics per the mission spec
3. **Thumbnail composition** — visual hooks, contrast, topic keywords
4. **Carousel visual progression** — shared theme with slide-specific emphasis
5. **Video scene improvements** — better scene card compositions
6. **Hindi content** — representative topic in Hindi
7. **Data visualization** — simple charts/infographics for financial topics
8. **Multiple layout families** — educational, news, infographic, comparison

## File locations

- Baseline outputs: `.local/m40/output-lab/baseline/`
- Index: `.local/m40/output-lab/baseline/index.json`
- Asset store: `.local/m40/output-lab/baseline/_store/`
