"""Professional HTML/CSS composition templates (Mission 40 corrective, sandbox, pre-T00).

Each template family produces a standalone HTML page with inline CSS and SVG, designed for
Playwright screenshot rendering at exact pixel dimensions. No external resources except
system fonts.

Template families:
- editorial_news: Financial news/analysis card with pull quote and category badge
- premium_infographic: Data-driven infographic with chart and key metrics
- hero_educational: Hero visual area + educational content
- data_market_update: Market data dashboard card
- step_explanation: Step-by-step process explanation
- concept_visual: Abstract concept visualization with icons
- thumbnail_bold: YouTube thumbnail with strong visual hook
- carousel_cover: Carousel opening slide
- carousel_content: Carousel content slide with visual
- carousel_data: Carousel slide with chart/data
- carousel_takeaway: Carousel closing/CTA slide
"""

from __future__ import annotations

from typing import Any

from brain_nexus.media.render.compositor.charts import compound_growth_chart, bar_chart


SANDBOX_WATERMARK = ('<div style="position:absolute;bottom:6px;left:10px;font-size:9px;'
                     'color:rgba(128,128,128,0.5);font-family:monospace">'
                     'SANDBOX · NOT BRAND APPROVED · SYNTHETIC</div>')

_BASE_FONTS = "Segoe UI, -apple-system, system-ui, Roboto, Noto Sans, sans-serif"
_HINDI_FONTS = "Noto Sans Devanagari, Mangal, " + _BASE_FONTS


def _html_page(body: str, *, width: int, height: int, bg: str = "#ffffff",
               fonts: str = _BASE_FONTS) -> str:
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><style>
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
html, body {{ width: {width}px; height: {height}px; overflow: hidden;
  font-family: {fonts}; background: {bg}; position: relative; }}
{SANDBOX_WATERMARK.replace('<div', '').replace('</div>', '')}
</style></head><body>
{body}
{SANDBOX_WATERMARK}
</body></html>"""


def editorial_news(
    *,
    width: int = 1080,
    height: int = 1080,
    category: str = "Market Analysis",
    headline: str,
    pull_quote: str = "",
    body: str = "",
    key_points: list[str] | None = None,
    source: str = "",
    disclaimer: str = "",
    chart_svg: str = "",
    palette: dict[str, str] | None = None,
) -> str:
    p = palette or {}
    primary = p.get("primary", "#1e3a5f")
    accent = p.get("accent", "#c8811a")
    text_color = p.get("text", "#1a1a2e")

    body_html = f'<p class="body">{body}</p>' if body else ""
    quote_html = (f'<div class="quote"><div class="quote-bar"></div>'
                  f'<p>{pull_quote}</p></div>') if pull_quote else ""
    source_html = f'<span class="source">{source}</span>' if source else ""
    disc_html = f'<span class="disclaimer"> · {disclaimer}</span>' if disclaimer else ""

    kp = key_points or []
    kp_html = ""
    if kp:
        items = "".join(f'<li>{pt}</li>' for pt in kp[:4])
        kp_html = f'<ul class="key-points">{items}</ul>'

    chart_html = f'<div class="chart-area">{chart_svg}</div>' if chart_svg else ""

    return _html_page(f"""
<div class="container">
  <div class="accent-bar"></div>
  <div class="main">
    <div class="top-row">
      <div class="badge">{category}</div>
    </div>
    <h1>{headline}</h1>
    {quote_html}
    {body_html}
    {kp_html}
    {chart_html}
    <div class="footer">
      {source_html}{disc_html}
    </div>
  </div>
</div>
<style>
.container {{ width: 100%; height: 100%; display: flex; position: relative; }}
.accent-bar {{ width: 8px; background: linear-gradient(180deg, {accent} 0%, {primary} 100%);
  flex-shrink: 0; }}
.main {{ flex: 1; padding: 48px 56px 36px; display: flex; flex-direction: column;
  background: #fafbfc; }}
.top-row {{ display: flex; align-items: center; margin-bottom: 20px; }}
.badge {{ display: inline-block; background: {primary}; color: #fff; font-size: 11px;
  font-weight: 700; padding: 5px 14px; border-radius: 4px; letter-spacing: 1.5px;
  text-transform: uppercase; }}
h1 {{ font-size: 42px; font-weight: 900; color: {text_color}; line-height: 1.1;
  letter-spacing: -1.5px; margin-bottom: 16px; }}
.quote {{ display: flex; align-items: stretch; gap: 14px; margin: 8px 0 14px; }}
.quote-bar {{ width: 4px; min-height: 100%; background: {accent}; border-radius: 2px;
  flex-shrink: 0; }}
.quote p {{ font-size: 20px; color: #475569; line-height: 1.4; font-style: italic; }}
.body {{ font-size: 17px; color: #475569; line-height: 1.65; margin-bottom: 12px; }}
.key-points {{ list-style: none; padding: 0; margin: 12px 0; display: grid;
  grid-template-columns: 1fr 1fr; gap: 10px; }}
.key-points li {{ font-size: 14px; color: #334155; padding: 12px 16px;
  background: #f1f5f9; border-radius: 8px; border-left: 3px solid {accent};
  line-height: 1.4; }}
.chart-area {{ flex: 1; min-height: 200px; display: flex; align-items: center; justify-content: center;
  background: rgba(0,0,0,0.02); border-radius: 10px; margin: 12px 0;
  border: 1px solid rgba(0,0,0,0.04); }}
.chart-area svg {{ max-width: 100%; max-height: 100%; }}
.footer {{ margin-top: auto; padding-top: 14px; border-top: 1px solid #e2e8f0;
  font-size: 11px; color: #94a3b8; }}
.source {{ color: {accent}; font-weight: 600; }}
.disclaimer {{ color: #94a3b8; }}
</style>
""", width=width, height=height)


def premium_infographic(
    *,
    width: int = 1080,
    height: int = 1080,
    title: str,
    subtitle: str = "",
    metrics: list[dict[str, str]] | None = None,
    chart_svg: str = "",
    footer_text: str = "",
    disclaimer: str = "",
    palette: dict[str, str] | None = None,
) -> str:
    p = palette or {}
    primary = p.get("primary", "#1e3a5f")
    accent = p.get("accent", "#c8811a")
    bg_dark = p.get("background_dark", "#0f172a")

    metrics = metrics or []
    metrics_html = ""
    if metrics:
        cards = "".join(
            f'<div class="metric"><div class="metric-value">{m["value"]}</div>'
            f'<div class="metric-label">{m["label"]}</div></div>'
            for m in metrics[:4]
        )
        metrics_html = f'<div class="metrics">{cards}</div>'

    chart_html = f'<div class="chart-area">{chart_svg}</div>' if chart_svg else ""
    sub_html = f'<p class="subtitle">{subtitle}</p>' if subtitle else ""
    disc_html = f'<p class="disclaimer">{disclaimer}</p>' if disclaimer else ""

    return _html_page(f"""
<div class="container">
  <div class="header">
    <div class="header-content">
      <h1>{title}</h1>
      {sub_html}
    </div>
    <div class="header-deco"></div>
  </div>
  <div class="body">
    {metrics_html}
    {chart_html}
  </div>
  <div class="footer">
    <span class="footer-text">{footer_text}</span>
    {disc_html}
  </div>
</div>
<style>
.container {{ width: 100%; height: 100%; display: flex; flex-direction: column;
  background: {bg_dark}; color: #fff; }}
.header {{ background: linear-gradient(135deg, {primary} 0%, {bg_dark} 100%);
  padding: 50px 60px 40px; position: relative; overflow: hidden; }}
.header-content {{ position: relative; z-index: 1; }}
.header-deco {{ position: absolute; top: -40px; right: -40px; width: 200px; height: 200px;
  border-radius: 50%; background: {accent}; opacity: 0.08; }}
h1 {{ font-size: 38px; font-weight: 800; letter-spacing: -1px; line-height: 1.2; }}
.subtitle {{ font-size: 18px; color: rgba(255,255,255,0.7); margin-top: 8px; }}
.body {{ flex: 1; padding: 30px 60px; display: flex; flex-direction: column; gap: 24px; }}
.metrics {{ display: grid; grid-template-columns: repeat({min(len(metrics), 4)}, 1fr); gap: 16px; }}
.metric {{ background: rgba(255,255,255,0.06); border-radius: 12px; padding: 20px;
  border: 1px solid rgba(255,255,255,0.08); }}
.metric-value {{ font-size: 32px; font-weight: 800; color: {accent}; }}
.metric-label {{ font-size: 13px; color: rgba(255,255,255,0.6); margin-top: 4px; text-transform: uppercase;
  letter-spacing: 0.5px; }}
.chart-area {{ flex: 1; display: flex; align-items: center; justify-content: center;
  background: rgba(255,255,255,0.03); border-radius: 12px; padding: 20px;
  border: 1px solid rgba(255,255,255,0.06); }}
.chart-area svg {{ max-width: 100%; max-height: 100%; }}
.chart-area svg text {{ fill: rgba(255,255,255,0.7); }}
.chart-area svg line {{ stroke: rgba(255,255,255,0.1); }}
.footer {{ padding: 16px 60px 20px; border-top: 1px solid rgba(255,255,255,0.06);
  display: flex; justify-content: space-between; align-items: center; }}
.footer-text {{ font-size: 12px; color: rgba(255,255,255,0.4); }}
.disclaimer {{ font-size: 10px; color: rgba(255,255,255,0.3); }}
</style>
""", width=width, height=height, bg=bg_dark)


def step_explanation(
    *,
    width: int = 1080,
    height: int = 1080,
    title: str,
    steps: list[dict[str, str]],
    footer_text: str = "",
    disclaimer: str = "",
    palette: dict[str, str] | None = None,
) -> str:
    p = palette or {}
    primary = p.get("primary", "#1e3a5f")
    accent = p.get("accent", "#c8811a")

    n = len(steps[:5])
    steps_html = ""
    for i, step in enumerate(steps[:5], 1):
        connector = '<div class="connector"></div>' if i < n else ""
        steps_html += f"""
        <div class="step">
          <div class="step-track">
            <div class="step-num">{i}</div>
            {connector}
          </div>
          <div class="step-content">
            <h3>{step.get('title', '')}</h3>
            <p>{step.get('text', '')}</p>
          </div>
        </div>"""

    disc_html = f'<p class="disclaimer">{disclaimer}</p>' if disclaimer else ""

    return _html_page(f"""
<div class="container">
  <div class="header">
    <div class="header-bg"></div>
    <div class="header-content">
      <div class="icon-circle">
        <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2">
          <path d="M12 2L2 7l10 5 10-5-10-5zM2 17l10 5 10-5M2 12l10 5 10-5"/>
        </svg>
      </div>
      <div>
        <div class="eyebrow">STEP-BY-STEP GUIDE</div>
        <h1>{title}</h1>
      </div>
    </div>
  </div>
  <div class="steps">
    {steps_html}
  </div>
  <div class="footer">
    <span>{footer_text}</span>
    {disc_html}
  </div>
</div>
<style>
.container {{ width: 100%; height: 100%; display: flex; flex-direction: column;
  background: #f8fafc; }}
.header {{ position: relative; padding: 44px 56px 36px; overflow: hidden; }}
.header-bg {{ position: absolute; inset: 0; background: linear-gradient(135deg, {primary} 0%, {primary}dd 100%); }}
.header-content {{ position: relative; z-index: 1; display: flex; align-items: center; gap: 20px; }}
.icon-circle {{ width: 52px; height: 52px; border-radius: 14px; background: rgba(255,255,255,0.15);
  display: flex; align-items: center; justify-content: center; flex-shrink: 0;
  border: 1px solid rgba(255,255,255,0.2); }}
.eyebrow {{ font-size: 11px; font-weight: 700; color: {accent}; letter-spacing: 2px;
  margin-bottom: 4px; }}
h1 {{ font-size: 30px; font-weight: 800; color: #fff; letter-spacing: -0.5px; line-height: 1.2; }}
.steps {{ flex: 1; padding: 20px 56px 16px; display: flex; flex-direction: column;
  gap: 0; }}
.step {{ display: flex; align-items: stretch; gap: 20px; padding: 20px 28px; flex: 1;
  background: #fff; border-radius: 14px; border: 1px solid #e2e8f0;
  box-shadow: 0 1px 3px rgba(0,0,0,0.04); margin-bottom: 10px; }}
.step:last-child {{ margin-bottom: 0; }}
.step-track {{ display: flex; flex-direction: column; align-items: center; }}
.step-num {{ width: 40px; height: 40px; border-radius: 50%; background: {accent};
  color: #fff; display: flex; align-items: center; justify-content: center;
  font-size: 17px; font-weight: 800; flex-shrink: 0; }}
.connector {{ flex: 1; width: 2px; background: {accent}44; margin: 4px 0 -14px; min-height: 10px; }}
.step-content {{ flex: 1; display: flex; flex-direction: column; justify-content: center; }}
.step-content h3 {{ font-size: 19px; font-weight: 700; color: #0f172a; margin-bottom: 6px; }}
.step-content p {{ font-size: 15px; color: #64748b; line-height: 1.55; }}
.footer {{ padding: 14px 56px; border-top: 1px solid #e2e8f0;
  display: flex; justify-content: space-between; font-size: 11px; color: #94a3b8;
  flex-shrink: 0; }}
.disclaimer {{ font-size: 10px; color: #94a3b8; }}
</style>
""", width=width, height=height)


def thumbnail_bold(
    *,
    width: int = 1280,
    height: int = 720,
    headline: str,
    subtitle: str = "",
    badge: str = "",
    palette: dict[str, str] | None = None,
    variant: str = "dark",
) -> str:
    p = palette or {}
    primary = p.get("primary", "#1e3a5f")
    accent = p.get("accent", "#c8811a")

    if variant == "dark":
        bg = f"linear-gradient(135deg, #0f172a 0%, {primary} 60%, #1e40af 100%)"
        text_color = "#ffffff"
    else:
        bg = f"linear-gradient(135deg, #f8fafc 0%, #e2e8f0 100%)"
        text_color = "#0f172a"

    badge_html = (f'<div class="badge">{badge}</div>') if badge else ""
    sub_html = f'<p class="subtitle">{subtitle}</p>' if subtitle else ""

    return _html_page(f"""
<div class="container">
  <div class="left">
    {badge_html}
    <h1>{headline}</h1>
    {sub_html}
  </div>
  <div class="right">
    <div class="deco-1"></div>
    <div class="deco-2"></div>
    <div class="deco-3"></div>
  </div>
  <div class="bottom-accent"></div>
</div>
<style>
.container {{ width: 100%; height: 100%; background: {bg}; display: flex;
  position: relative; overflow: hidden; }}
.left {{ flex: 1; padding: 60px 50px; display: flex; flex-direction: column;
  justify-content: center; z-index: 1; }}
.badge {{ display: inline-block; background: {accent}; color: #fff; font-size: 14px;
  font-weight: 700; padding: 6px 18px; border-radius: 6px;
  text-transform: uppercase; letter-spacing: 1.5px; margin-bottom: 20px;
  align-self: flex-start; }}
h1 {{ font-size: 56px; font-weight: 900; color: {text_color}; line-height: 1.1;
  letter-spacing: -2px; max-width: 85%; }}
.subtitle {{ font-size: 22px; color: {"rgba(255,255,255,0.7)" if variant == "dark" else "#64748b"};
  margin-top: 16px; line-height: 1.4; max-width: 80%; }}
.right {{ width: 38%; position: relative; }}
.deco-1 {{ position: absolute; top: -40px; right: -20px; width: 320px; height: 320px;
  border-radius: 50%; background: {accent}; opacity: 0.2; }}
.deco-2 {{ position: absolute; bottom: 20px; right: 80px; width: 180px; height: 180px;
  border-radius: 50%; background: rgba(255,255,255,0.06);
  border: 2px solid rgba(255,255,255,0.08); }}
.deco-3 {{ position: absolute; top: 45%; right: 30px; width: 180px; height: 4px;
  background: {accent}; opacity: 0.7; transform: rotate(-30deg); border-radius: 2px; }}
.right::after {{ content: ''; position: absolute; top: 30%; left: 10%; width: 100px; height: 100px;
  border: 1px solid rgba(255,255,255,0.06); border-radius: 16px;
  transform: rotate(20deg); }}
.bottom-accent {{ position: absolute; bottom: 0; left: 0; right: 0; height: 5px;
  background: linear-gradient(90deg, {accent}, transparent 60%); }}
</style>
""", width=width, height=height, bg="#0f172a" if variant == "dark" else "#f8fafc")


def carousel_cover(
    *,
    width: int = 1080,
    height: int = 1080,
    title: str,
    subtitle: str = "",
    slide_count: int = 5,
    tags: list[str] | None = None,
    palette: dict[str, str] | None = None,
) -> str:
    p = palette or {}
    primary = p.get("primary", "#1e3a5f")
    accent = p.get("accent", "#c8811a")

    dots = "".join(f'<div class="dot{" active" if i == 0 else ""}"></div>' for i in range(slide_count))
    sub_html = f'<p class="subtitle">{subtitle}</p>' if subtitle else ""

    tags_list = tags or []
    tags_html = ""
    if tags_list:
        items = "".join(f'<span class="tag">{t}</span>' for t in tags_list[:5])
        tags_html = f'<div class="tags">{items}</div>'

    icon_svg = (f'<svg width="80" height="80" viewBox="0 0 80 80" fill="none" xmlns="http://www.w3.org/2000/svg">'
                f'<rect x="4" y="4" width="72" height="72" rx="16" stroke="{accent}" stroke-width="2" opacity="0.3"/>'
                f'<rect x="16" y="16" width="48" height="48" rx="10" stroke="{accent}" stroke-width="2" opacity="0.5"/>'
                f'<circle cx="40" cy="40" r="12" fill="{accent}" opacity="0.15"/>'
                f'<circle cx="40" cy="40" r="6" fill="{accent}" opacity="0.6"/></svg>')

    return _html_page(f"""
<div class="container">
  <div class="bg-pattern">
    <svg width="100%" height="100%" xmlns="http://www.w3.org/2000/svg">
      <defs><pattern id="grid" width="60" height="60" patternUnits="userSpaceOnUse">
        <path d="M 60 0 L 0 0 0 60" fill="none" stroke="rgba(255,255,255,0.03)" stroke-width="1"/>
      </pattern></defs>
      <rect width="100%" height="100%" fill="url(#grid)"/>
    </svg>
  </div>
  <div class="glow glow-1"></div>
  <div class="glow glow-2"></div>
  <div class="top-area">
    <div class="slide-label">01 / {slide_count:02d}</div>
    <div class="eyebrow">SWIPE TO LEARN →</div>
  </div>
  <div class="content">
    <div class="icon">{icon_svg}</div>
    <h1>{title}</h1>
    {sub_html}
    {tags_html}
  </div>
  <div class="bottom-area">
    <div class="dots">{dots}</div>
    <div class="bottom-bar"></div>
  </div>
</div>
<style>
.container {{ width: 100%; height: 100%; background: linear-gradient(160deg, {primary} 0%, #0f172a 100%);
  display: flex; flex-direction: column; position: relative; overflow: hidden; }}
.bg-pattern {{ position: absolute; inset: 0; z-index: 0; }}
.glow {{ position: absolute; border-radius: 50%; filter: blur(60px); }}
.glow-1 {{ width: 400px; height: 400px; top: -100px; right: -60px;
  background: {accent}; opacity: 0.06; }}
.glow-2 {{ width: 300px; height: 300px; bottom: -60px; left: -40px;
  background: {primary}; opacity: 0.12; }}
.top-area {{ padding: 40px 56px 0; position: relative; z-index: 1;
  display: flex; justify-content: space-between; align-items: center; }}
.slide-label {{ font-size: 13px; font-weight: 600; color: rgba(255,255,255,0.3);
  letter-spacing: 2px; font-variant-numeric: tabular-nums; }}
.eyebrow {{ font-size: 12px; font-weight: 700; color: {accent}; letter-spacing: 2.5px;
  text-transform: uppercase; }}
.content {{ flex: 1; display: flex; flex-direction: column; justify-content: center;
  align-items: center; text-align: center; padding: 0 64px; position: relative; z-index: 1; }}
.icon {{ margin-bottom: 28px; }}
h1 {{ font-size: 48px; font-weight: 900; color: #fff; line-height: 1.12;
  letter-spacing: -1.5px; margin-bottom: 14px; }}
.subtitle {{ font-size: 20px; color: rgba(255,255,255,0.55); line-height: 1.4; margin-bottom: 20px; }}
.tags {{ display: flex; flex-wrap: wrap; gap: 8px; justify-content: center; }}
.tag {{ font-size: 12px; font-weight: 600; color: rgba(255,255,255,0.7);
  background: rgba(255,255,255,0.08); padding: 6px 16px; border-radius: 20px;
  letter-spacing: 0.5px; border: 1px solid rgba(255,255,255,0.06); }}
.bottom-area {{ padding: 0 56px 40px; position: relative; z-index: 1;
  display: flex; flex-direction: column; align-items: center; gap: 16px; }}
.dots {{ display: flex; gap: 8px; }}
.dot {{ width: 10px; height: 10px; border-radius: 50%; background: rgba(255,255,255,0.2); }}
.dot.active {{ background: {accent}; width: 28px; border-radius: 5px; }}
.bottom-bar {{ width: 100%; height: 3px;
  background: linear-gradient(90deg, transparent, {accent}, transparent); }}
</style>
""", width=width, height=height, bg="#0f172a")


def carousel_content(
    *,
    width: int = 1080,
    height: int = 1080,
    slide_num: int = 2,
    total_slides: int = 5,
    heading: str,
    subheading: str = "",
    body: str,
    icon_svg: str = "",
    palette: dict[str, str] | None = None,
) -> str:
    p = palette or {}
    primary = p.get("primary", "#1e3a5f")
    accent = p.get("accent", "#c8811a")

    icon_html = (f'<div class="icon-area">{icon_svg}</div>') if icon_svg else ""
    sub_html = f'<p class="subheading">{subheading}</p>' if subheading else ""
    dots = "".join(f'<div class="dot{" active" if i == slide_num - 1 else ""}"></div>'
                   for i in range(total_slides))

    return _html_page(f"""
<div class="container">
  <div class="header-band">
    <div class="header-bg"></div>
    <div class="header-content">
      <span class="num">{slide_num:02d}</span>
      <span class="of">/ {total_slides:02d}</span>
    </div>
    <h2>{heading}</h2>
    {sub_html}
  </div>
  <div class="main-area">
    <div class="content">
      {icon_html}
      <div class="body-card">
        <div class="card-accent"></div>
        <p>{body}</p>
      </div>
    </div>
    <div class="footer">
      <div class="dots">{dots}</div>
    </div>
  </div>
</div>
<style>
.container {{ width: 100%; height: 100%; display: flex; flex-direction: column;
  background: #f8fafc; }}
.header-band {{ position: relative; padding: 48px 56px 44px; overflow: hidden; min-height: 38%; }}
.header-bg {{ position: absolute; inset: 0;
  background: linear-gradient(135deg, {primary} 0%, {primary}dd 100%); }}
.header-band::after {{ content: ''; position: absolute; bottom: -40px; right: -40px;
  width: 180px; height: 180px; border-radius: 50%;
  border: 2px solid rgba(255,255,255,0.08); }}
.header-content {{ position: relative; z-index: 1; display: flex; align-items: baseline;
  gap: 6px; margin-bottom: 16px; }}
.num {{ font-size: 64px; font-weight: 900; color: {accent}; line-height: 1; }}
.of {{ font-size: 22px; font-weight: 600; color: rgba(255,255,255,0.4); }}
h2 {{ position: relative; z-index: 1; font-size: 42px; font-weight: 800; color: #fff;
  letter-spacing: -0.5px; line-height: 1.15; }}
.subheading {{ position: relative; z-index: 1; font-size: 16px; color: rgba(255,255,255,0.5);
  margin-top: 8px; font-weight: 500; letter-spacing: 0.5px; }}
.main-area {{ flex: 1; display: flex; flex-direction: column; padding: 40px 56px 44px; }}
.content {{ flex: 1; display: flex; flex-direction: column; justify-content: center; }}
.icon-area {{ width: 64px; height: 64px; background: {primary}12; border-radius: 16px;
  display: flex; align-items: center; justify-content: center; margin-bottom: 20px;
  border: 1px solid {primary}20; }}
.icon-area svg {{ width: 32px; height: 32px; }}
.body-card {{ background: #fff; border-radius: 16px; padding: 32px 36px;
  border: 1px solid #e2e8f0; box-shadow: 0 4px 16px rgba(0,0,0,0.06);
  position: relative; overflow: hidden; }}
.card-accent {{ position: absolute; left: 0; top: 0; bottom: 0; width: 5px;
  background: linear-gradient(180deg, {accent}, {primary}); }}
.body-card p {{ font-size: 21px; color: #475569; line-height: 1.65; padding-left: 12px; }}
.footer {{ padding-top: 24px; }}
.dots {{ display: flex; gap: 6px; }}
.dot {{ width: 8px; height: 8px; border-radius: 50%; background: #e2e8f0; }}
.dot.active {{ background: {accent}; width: 24px; border-radius: 4px; }}
</style>
""", width=width, height=height)


def carousel_data(
    *,
    width: int = 1080,
    height: int = 1080,
    slide_num: int = 3,
    total_slides: int = 5,
    heading: str,
    chart_svg: str,
    caption: str = "",
    palette: dict[str, str] | None = None,
) -> str:
    p = palette or {}
    primary = p.get("primary", "#1e3a5f")
    accent = p.get("accent", "#c8811a")

    cap_html = f'<p class="caption">{caption}</p>' if caption else ""
    dots = "".join(f'<div class="dot{" active" if i == slide_num - 1 else ""}"></div>'
                   for i in range(total_slides))

    return _html_page(f"""
<div class="container">
  <div class="header">
    <span class="num">{slide_num:02d}</span>
    <h2>{heading}</h2>
  </div>
  <div class="chart-container">
    {chart_svg}
  </div>
  {cap_html}
  <div class="footer">
    <div class="dots">{dots}</div>
  </div>
</div>
<style>
.container {{ width: 100%; height: 100%; background: #fff; display: flex;
  flex-direction: column; padding: 60px; }}
.header {{ display: flex; align-items: baseline; gap: 16px; margin-bottom: 20px; }}
.num {{ font-size: 36px; font-weight: 900; color: {accent}; }}
h2 {{ font-size: 30px; font-weight: 700; color: #0f172a; }}
.chart-container {{ flex: 1; display: flex; align-items: center; justify-content: center;
  background: #f8fafc; border-radius: 16px; padding: 24px;
  border: 1px solid #e2e8f0; }}
.chart-container svg {{ max-width: 100%; max-height: 100%; }}
.caption {{ font-size: 15px; color: #64748b; margin-top: 12px; text-align: center; }}
.footer {{ padding-top: 20px; }}
.dots {{ display: flex; gap: 6px; }}
.dot {{ width: 8px; height: 8px; border-radius: 50%; background: #e2e8f0; }}
.dot.active {{ background: {accent}; width: 24px; border-radius: 4px; }}
</style>
""", width=width, height=height)


def carousel_takeaway(
    *,
    width: int = 1080,
    height: int = 1080,
    slide_num: int = 5,
    total_slides: int = 5,
    heading: str,
    takeaways: list[str],
    cta: str = "",
    disclaimer: str = "",
    palette: dict[str, str] | None = None,
) -> str:
    p = palette or {}
    primary = p.get("primary", "#1e3a5f")
    accent = p.get("accent", "#c8811a")

    items = "".join(f'<div class="item"><div class="check">✓</div><p>{t}</p></div>' for t in takeaways[:4])
    cta_html = f'<div class="cta">{cta}</div>' if cta else ""
    disc_html = f'<p class="disclaimer">{disclaimer}</p>' if disclaimer else ""
    dots = "".join(f'<div class="dot{" active" if i == slide_num - 1 else ""}"></div>'
                   for i in range(total_slides))

    return _html_page(f"""
<div class="container">
  <div class="main">
    <h2>{heading}</h2>
    <div class="items">{items}</div>
    {cta_html}
  </div>
  <div class="footer">
    <div class="dots">{dots}</div>
    {disc_html}
  </div>
</div>
<style>
.container {{ width: 100%; height: 100%; background: linear-gradient(160deg, {primary} 0%, #0f172a 100%);
  display: flex; flex-direction: column; padding: 60px; color: #fff; }}
.main {{ flex: 1; display: flex; flex-direction: column; justify-content: center; }}
h2 {{ font-size: 36px; font-weight: 800; margin-bottom: 32px; letter-spacing: -0.5px; }}
.items {{ display: flex; flex-direction: column; gap: 16px; }}
.item {{ display: flex; align-items: flex-start; gap: 16px;
  background: rgba(255,255,255,0.06); border-radius: 12px; padding: 18px 20px;
  border: 1px solid rgba(255,255,255,0.08); }}
.check {{ width: 28px; height: 28px; background: {accent}; color: #fff;
  border-radius: 50%; display: flex; align-items: center; justify-content: center;
  font-size: 14px; font-weight: 700; flex-shrink: 0; }}
.item p {{ font-size: 18px; line-height: 1.5; color: rgba(255,255,255,0.9); }}
.cta {{ margin-top: 32px; background: {accent}; color: #fff; font-size: 18px;
  font-weight: 700; padding: 16px 32px; border-radius: 12px; text-align: center;
  letter-spacing: 0.5px; }}
.footer {{ padding-top: 20px; display: flex; justify-content: space-between; align-items: center; }}
.dots {{ display: flex; gap: 6px; }}
.dot {{ width: 8px; height: 8px; border-radius: 50%; background: rgba(255,255,255,0.2); }}
.dot.active {{ background: {accent}; width: 24px; border-radius: 4px; }}
.disclaimer {{ font-size: 10px; color: rgba(255,255,255,0.3); }}
</style>
""", width=width, height=height, bg="#0f172a")


# ---- Video scene card templates ----

def scene_title(
    *,
    width: int = 1080,
    height: int = 1920,
    text: str,
    scene_label: str = "",
    palette: dict[str, str] | None = None,
) -> str:
    p = palette or {}
    primary = p.get("primary", "#1e3a5f")
    accent = p.get("accent", "#c8811a")

    label_html = (f'<div class="scene-label">{scene_label}</div>') if scene_label else ""

    return _html_page(f"""
<div class="container">
  <div class="bg-deco">
    <div class="line l1"></div>
    <div class="line l2"></div>
    <div class="circle c1"></div>
    <div class="circle c2"></div>
    <div class="grid-overlay"></div>
  </div>
  <div class="content">
    <div class="accent-bar"></div>
    <h1>{text}</h1>
    <div class="underline"></div>
  </div>
  {label_html}
</div>
<style>
.container {{ width: 100%; height: 100%; display: flex; flex-direction: column;
  align-items: center; justify-content: center;
  background: linear-gradient(160deg, {primary} 0%, #0f172a 50%, #0a0e1a 100%);
  position: relative; overflow: hidden; }}
.bg-deco {{ position: absolute; inset: 0; }}
.line {{ position: absolute; background: rgba(255,255,255,0.04); }}
.l1 {{ width: 2px; height: 60%; top: 10%; left: 15%; transform: rotate(15deg); }}
.l2 {{ width: 2px; height: 50%; bottom: 5%; right: 20%; transform: rotate(-20deg); }}
.circle {{ position: absolute; border-radius: 50%; border: 1px solid rgba(255,255,255,0.05); }}
.c1 {{ width: 400px; height: 400px; top: -100px; right: -100px; }}
.c2 {{ width: 300px; height: 300px; bottom: -80px; left: -80px; }}
.grid-overlay {{ position: absolute; inset: 0;
  background: repeating-linear-gradient(0deg, transparent, transparent 59px,
  rgba(255,255,255,0.01) 59px, rgba(255,255,255,0.01) 60px),
  repeating-linear-gradient(90deg, transparent, transparent 59px,
  rgba(255,255,255,0.01) 59px, rgba(255,255,255,0.01) 60px); }}
.content {{ position: relative; z-index: 1; text-align: center; padding: 0 10%; max-width: 90%; }}
.accent-bar {{ width: 60px; height: 4px; background: {accent}; margin: 0 auto 32px;
  border-radius: 2px; }}
h1 {{ font-size: {min(64, max(36, int(width * 0.052)))}px; font-weight: 900; color: #fff;
  line-height: 1.15; letter-spacing: -1.5px; text-shadow: 0 2px 20px rgba(0,0,0,0.3); }}
.underline {{ width: 120px; height: 3px; margin: 28px auto 0;
  background: linear-gradient(90deg, transparent, {accent}, transparent); }}
.scene-label {{ position: absolute; bottom: 24px; left: 50%; transform: translateX(-50%);
  font-size: 11px; color: rgba(255,255,255,0.25); letter-spacing: 2px;
  text-transform: uppercase; font-weight: 600; }}
</style>
""", width=width, height=height, bg="#0a0e1a")


def scene_body(
    *,
    width: int = 1080,
    height: int = 1920,
    text: str,
    scene_label: str = "",
    palette: dict[str, str] | None = None,
) -> str:
    p = palette or {}
    primary = p.get("primary", "#1e3a5f")
    accent = p.get("accent", "#c8811a")

    label_html = (f'<div class="scene-label">{scene_label}</div>') if scene_label else ""

    return _html_page(f"""
<div class="container">
  <div class="bg-shape"></div>
  <div class="content">
    <div class="card">
      <div class="card-accent"></div>
      <div class="card-inner">
        <div class="icon-row">
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none"
            stroke="{accent}" stroke-width="2" stroke-linecap="round">
            <circle cx="12" cy="12" r="10"/><path d="M12 16v-4M12 8h.01"/>
          </svg>
        </div>
        <p class="body-text">{text}</p>
      </div>
    </div>
  </div>
  {label_html}
</div>
<style>
.container {{ width: 100%; height: 100%; display: flex; align-items: center;
  justify-content: center;
  background: linear-gradient(170deg, #0f172a 0%, {primary}cc 100%);
  position: relative; overflow: hidden; }}
.bg-shape {{ position: absolute; width: 500px; height: 500px; border-radius: 50%;
  top: -150px; right: -150px; background: radial-gradient(circle, {accent}10 0%, transparent 70%); }}
.content {{ position: relative; z-index: 1; width: 85%; max-width: 85%; }}
.card {{ background: rgba(255,255,255,0.06); border-radius: 20px; overflow: hidden;
  border: 1px solid rgba(255,255,255,0.08);
  box-shadow: 0 8px 32px rgba(0,0,0,0.3); position: relative; }}
.card-accent {{ position: absolute; left: 0; top: 0; bottom: 0; width: 5px;
  background: linear-gradient(180deg, {accent}, {primary}); }}
.card-inner {{ padding: 48px 44px 48px 52px; }}
.icon-row {{ margin-bottom: 20px; }}
.body-text {{ font-size: {min(28, max(18, int(width * 0.024)))}px; color: rgba(255,255,255,0.92);
  line-height: 1.65; }}
.scene-label {{ position: absolute; bottom: 24px; left: 50%; transform: translateX(-50%);
  font-size: 11px; color: rgba(255,255,255,0.25); letter-spacing: 2px;
  text-transform: uppercase; font-weight: 600; }}
</style>
""", width=width, height=height, bg="#0f172a")


def scene_end(
    *,
    width: int = 1080,
    height: int = 1920,
    text: str,
    scene_label: str = "",
    palette: dict[str, str] | None = None,
) -> str:
    p = palette or {}
    primary = p.get("primary", "#1e3a5f")
    accent = p.get("accent", "#c8811a")

    label_html = (f'<div class="scene-label">{scene_label}</div>') if scene_label else ""

    return _html_page(f"""
<div class="container">
  <div class="bg-deco">
    <div class="ring r1"></div>
    <div class="ring r2"></div>
    <div class="ray"></div>
  </div>
  <div class="content">
    <div class="icon-circle">
      <svg width="36" height="36" viewBox="0 0 24 24" fill="none"
        stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
        <path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/>
        <polyline points="22 4 12 14.01 9 11.01"/>
      </svg>
    </div>
    <h1>{text}</h1>
    <div class="bottom-line"></div>
  </div>
  {label_html}
</div>
<style>
.container {{ width: 100%; height: 100%; display: flex; align-items: center;
  justify-content: center;
  background: linear-gradient(160deg, #0a0e1a 0%, {primary} 60%, {accent}40 100%);
  position: relative; overflow: hidden; }}
.bg-deco {{ position: absolute; inset: 0; }}
.ring {{ position: absolute; border-radius: 50%; border: 1px solid rgba(255,255,255,0.04); }}
.r1 {{ width: 500px; height: 500px; top: 50%; left: 50%;
  transform: translate(-50%, -50%); }}
.r2 {{ width: 700px; height: 700px; top: 50%; left: 50%;
  transform: translate(-50%, -50%); }}
.ray {{ position: absolute; top: 0; left: 50%; width: 1px; height: 100%;
  background: linear-gradient(180deg, transparent 20%, {accent}20 50%, transparent 80%); }}
.content {{ position: relative; z-index: 1; text-align: center; padding: 0 12%; }}
.icon-circle {{ width: 72px; height: 72px; border-radius: 50%; background: {accent};
  display: flex; align-items: center; justify-content: center; margin: 0 auto 36px;
  box-shadow: 0 0 40px {accent}30; }}
h1 {{ font-size: {min(52, max(32, int(width * 0.044)))}px; font-weight: 800; color: #fff;
  line-height: 1.2; letter-spacing: -1px; }}
.bottom-line {{ width: 80px; height: 3px; margin: 32px auto 0;
  background: linear-gradient(90deg, transparent, rgba(255,255,255,0.3), transparent); }}
.scene-label {{ position: absolute; bottom: 24px; left: 50%; transform: translateX(-50%);
  font-size: 11px; color: rgba(255,255,255,0.25); letter-spacing: 2px;
  text-transform: uppercase; font-weight: 600; }}
</style>
""", width=width, height=height, bg="#0a0e1a")


def scene_disclosure(
    *,
    width: int = 1080,
    height: int = 1920,
    text: str,
    scene_label: str = "",
    palette: dict[str, str] | None = None,
) -> str:
    p = palette or {}
    primary = p.get("primary", "#1e3a5f")
    accent = p.get("accent", "#c8811a")

    label_html = (f'<div class="scene-label">{scene_label}</div>') if scene_label else ""

    return _html_page(f"""
<div class="container">
  <div class="top-bar"></div>
  <div class="content">
    <div class="icon-shield">
      <svg width="24" height="24" viewBox="0 0 24 24" fill="none"
        stroke="{accent}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
        <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>
      </svg>
    </div>
    <div class="label">IMPORTANT DISCLOSURE</div>
    <p class="disclosure-text">{text}</p>
  </div>
  {label_html}
</div>
<style>
.container {{ width: 100%; height: 100%; display: flex; flex-direction: column;
  align-items: center; justify-content: center;
  background: #0f172a; position: relative; }}
.top-bar {{ position: absolute; top: 0; left: 0; right: 0; height: 4px;
  background: linear-gradient(90deg, {accent}, {primary}, {accent}); }}
.content {{ text-align: center; padding: 0 12%; max-width: 90%; }}
.icon-shield {{ width: 56px; height: 56px; border-radius: 14px;
  background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.08);
  display: flex; align-items: center; justify-content: center; margin: 0 auto 24px; }}
.label {{ font-size: 12px; font-weight: 700; color: {accent}; letter-spacing: 3px;
  margin-bottom: 20px; }}
.disclosure-text {{ font-size: {min(20, max(14, int(width * 0.016)))}px;
  color: rgba(255,255,255,0.65); line-height: 1.7; }}
.scene-label {{ position: absolute; bottom: 24px; left: 50%; transform: translateX(-50%);
  font-size: 11px; color: rgba(255,255,255,0.2); letter-spacing: 2px;
  text-transform: uppercase; font-weight: 600; }}
</style>
""", width=width, height=height, bg="#0f172a")


SCENE_LAYOUT_TO_TEMPLATE: dict[str, str] = {
    "title_card": "scene_title",
    "text_card": "scene_body",
    "end_card": "scene_end",
    "disclosure_card": "scene_disclosure",
}


# ---- Convenience dispatcher ----

TEMPLATE_REGISTRY: dict[str, Any] = {
    "editorial_news": editorial_news,
    "premium_infographic": premium_infographic,
    "step_explanation": step_explanation,
    "thumbnail_bold": thumbnail_bold,
    "carousel_cover": carousel_cover,
    "carousel_content": carousel_content,
    "carousel_data": carousel_data,
    "carousel_takeaway": carousel_takeaway,
    "scene_title": scene_title,
    "scene_body": scene_body,
    "scene_end": scene_end,
    "scene_disclosure": scene_disclosure,
}


def compose_creative(template: str, **kwargs: Any) -> str:
    fn = TEMPLATE_REGISTRY.get(template)
    if fn is None:
        raise ValueError(f"Unknown template {template!r}; choose from {sorted(TEMPLATE_REGISTRY)}")
    return fn(**kwargs)


__all__ = ["SCENE_LAYOUT_TO_TEMPLATE", "TEMPLATE_REGISTRY", "compose_creative",
           "editorial_news", "premium_infographic", "step_explanation", "thumbnail_bold",
           "carousel_cover", "carousel_content", "carousel_data", "carousel_takeaway",
           "scene_title", "scene_body", "scene_end", "scene_disclosure"]
