"""Layered HTML pages for the eight layout families (Mission 41 Lane C, operator-approved beyond RC4; sandbox, pre-T00).

Every page is one self-contained document: CSS inline, fonts as data URIs (``fonts``), artwork and charts as inline SVG,
all caller text HTML-escaped (``html.escape``), no script but the page API below, no URL of any kind. Every visual
element carries ``data-layer`` (``background``, ``artwork``, ``surface``, ``chart``, ``typography``, ``furniture``) and
``data-el`` (its id), so the renderer can draw any layer or element alone, transparent, at the same position: statics
are composited from layer images, motion scenes animate the same elements, and a repair re-renders one layer only.

Page API (``window.__bn``): ``prepare()`` fits text (each ``[data-fit-box]`` shrinks its ``[data-fit]`` children in
6 % steps, never below 0.6, until no overflow and every element is within its ``data-max-lines``) and loads every
glyph; ``show(shot)`` selects layers / one element / chart progress; ``metrics()`` reports element boxes, font sizes,
lines, overflow, fit scale and glyphs that fell back to a non-embedded font (measured: two different generic
fallbacks give different widths only when the embedded font lacks the glyph).
"""

from __future__ import annotations

import html as _html
from dataclasses import dataclass, field
from typing import Any

from brain_nexus.media.creative.design import TypeScale
from brain_nexus.media.creative.fonts import FontSet, font_stack
from brain_nexus.media.creative.palette import Palette, contrast, mix

E = _html.escape


@dataclass
class Cell:
    title: str
    text: str = ""


@dataclass
class Side:
    label: str
    figure: str = ""
    caption: str = ""
    points: list[str] = field(default_factory=list)
    ratio: float | None = None  # value / largest compared value, both from one verified calculation


@dataclass
class PageSpec:
    unit_id: str
    width: int
    height: int
    safe: dict[str, int]
    palette: Palette
    scale: TypeScale
    fonts: FontSet
    family: str
    composition: str
    kicker: str = ""
    headline: str = ""
    highlight: str = ""
    body: str = ""
    points: list[str] = field(default_factory=list)
    cells: list[Cell] = field(default_factory=list)
    figure: str = ""
    figure_label: str = ""
    figure_caption: str = ""
    sides: list[Side] = field(default_factory=list)
    myth: str = ""
    fact: str = ""
    milestones: list[tuple[str, str]] = field(default_factory=list)  # (x label, verified value text)
    chart_svg: str = ""
    artwork_svg: str = ""
    artwork_tones: tuple[str, ...] = ()  # provider image: its measured colours (default: the palette's artwork tones)
    disclaimer: str = ""
    source_line: str = ""
    counter: str = ""
    badge: str = "Synthetic sandbox render"
    brand_name: str = ""
    video: bool = False
    presenter: dict[str, int] | None = None  # {x,y,w,h}: a reserved window (video presenter scenes)
    lower_third: tuple[str, str] | None = None
    max_lines: dict[str, int] = field(default_factory=dict)
    thumb: bool = False  # thumbnail: one big message, display sizes boosted


# ---- page API ---------------------------------------------------------------------------------------------------
_JS = r"""
(function(){
const cnv=document.createElement('canvas').getContext('2d');
function lh(n){const cs=getComputedStyle(n);const v=parseFloat(cs.lineHeight);return isNaN(v)?parseFloat(cs.fontSize)*1.2:v;}
function lines(n){const r=n.getBoundingClientRect();return Math.max(1,Math.round(r.height/lh(n)));}
function fallback(text,weight){const out=new Set();for(const ch of new Set(Array.from(text))){if(/\s/.test(ch))continue;
 cnv.font=weight+" 48px 'BN Sans', monospace";const a=cnv.measureText(ch).width;
 cnv.font=weight+" 48px 'BN Sans', serif";const b=cnv.measureText(ch).width;if(Math.abs(a-b)>0.01)out.add(ch);}return Array.from(out);}
function extent(box){const b=box.getBoundingClientRect();let top=b.top,bot=b.top,right=b.left;
 for(const c of box.children){const r=c.getBoundingClientRect();if(r.width===0&&r.height===0)continue;top=Math.min(top,r.top);bot=Math.max(bot,r.bottom);right=Math.max(right,r.right);}
 return {over:(top<b.top-1)||(bot>b.bottom+1)||(right>b.right+1)};}
function fit(){for(const box of document.querySelectorAll('[data-fit-box]')){const items=Array.from(box.querySelectorAll('[data-fit]'));
 const base=items.map(n=>parseFloat(getComputedStyle(n).fontSize));let s=1.0,ok=false;
 for(let k=0;k<12;k++){items.forEach((n,i)=>{n.style.fontSize=(base[i]*s)+'px';});
  const linesOk=items.every(n=>lines(n)<=parseInt(n.dataset.maxLines||'99'));
  const fits=!extent(box).over&&box.scrollWidth<=box.clientWidth+1&&items.every(n=>n.scrollWidth<=n.clientWidth+1);
  if(linesOk&&fits){ok=true;break;} if(s*0.94<0.6)break; s*=0.94;}
 items.forEach(n=>{n.dataset.fitScale=s.toFixed(3);n.dataset.fitOk=ok?'1':'0';});box.dataset.fitScale=s.toFixed(3);box.dataset.fitOk=ok?'1':'0';}}
function progress(p){const q=Math.max(0,Math.min(1,p));document.documentElement.style.setProperty('--p',q);
 document.querySelectorAll('[data-anim="reveal"]').forEach(n=>{n.setAttribute('width',String(parseFloat(n.dataset.full)*q));});
 document.querySelectorAll('[data-anim="bar"]').forEach(n=>{const f=parseFloat(n.dataset.full),b=parseFloat(n.dataset.base);
  const t=Math.max(0,Math.min(1,(q-parseFloat(n.dataset.delay||'0'))/Math.max(0.05,1-parseFloat(n.dataset.delay||'0'))));
  const e=1-Math.pow(1-t,3);n.setAttribute('height',String(f*e));n.setAttribute('y',String(b-f*e));});
 document.querySelectorAll('[data-anim="appear"]').forEach(n=>{n.style.opacity=(q>=parseFloat(n.dataset.at||'1')-1e-6)?'1':'0';});}
window.__bn={
 async prepare(){const all=document.body.innerText;for(const w of [300,400,500,600,700,800,900]){try{await document.fonts.load(w+" 48px 'BN Sans'",all);}catch(e){}}
  await document.fonts.ready;fit();progress(1);},
 metrics(){const out=[];document.querySelectorAll('[data-el]').forEach(n=>{const r=n.getBoundingClientRect();const cs=getComputedStyle(n);
  const t=n.dataset.text==='1'?n.innerText:'';out.push({id:n.dataset.el,layer:n.dataset.layer||null,role:n.dataset.role||null,
  box:{x:r.x,y:r.y,w:r.width,h:r.height},font_px:parseFloat(cs.fontSize),weight:cs.fontWeight,lines:t?lines(n):0,
  max_lines:parseInt(n.dataset.maxLines||'0'),overflow:t?(n.scrollWidth>n.clientWidth+1):false,
  fit_scale:parseFloat(n.dataset.fitScale||'1'),fit_ok:n.dataset.fitOk!=='0',chars:t.length,text:t.slice(0,600),
  fallback:t?fallback(t,cs.fontWeight):[],color:cs.color});});
  const st=Array.from(document.querySelectorAll('svg text')).map(n=>n.textContent).join(' ');
  out.push({id:'svg_text',layer:'chart',role:'svg_text',box:null,font_px:0,weight:'400',lines:0,max_lines:0,overflow:false,fit_scale:1,fit_ok:true,chars:st.length,text:st.slice(0,600),fallback:st?fallback(st,'400'):[],color:''});
  const boxes=Array.from(document.querySelectorAll('[data-fit-box]')).map(b=>({id:b.dataset.fitBox,fit_ok:b.dataset.fitOk!=='0',scale:parseFloat(b.dataset.fitScale||'1')}));
  const tn=Array.from(document.querySelectorAll('[data-text="1"]')).filter(n=>n.innerText.trim().length>0);const coll=[];
  for(let i=0;i<tn.length;i++)for(let j=i+1;j<tn.length;j++){const a=tn[i],b=tn[j];if(a.contains(b)||b.contains(a))continue;
   const p=a.getBoundingClientRect(),q=b.getBoundingClientRect();const ox=Math.min(p.right,q.right)-Math.max(p.left,q.left);
   const oy=Math.min(p.bottom,q.bottom)-Math.max(p.top,q.top);if(ox>4&&oy>4)coll.push({a:a.dataset.el,b:b.dataset.el,w:ox,h:oy});}
  const clipped=tn.filter(n=>{const r=n.getBoundingClientRect();let a=n.parentElement;
   while(a&&a!==document.body){const cs=getComputedStyle(a);if(cs.overflow!=='visible'||cs.overflowY!=='visible'){const q=a.getBoundingClientRect();
    return r.bottom>q.bottom+1||r.top<q.top-1||r.right>q.right+1||r.left<q.left-1;}a=a.parentElement;}return false;}).map(n=>n.dataset.el);
  const outside=tn.filter(n=>{const r=n.getBoundingClientRect();return r.left<-1||r.top<-1||r.right>innerWidth+1||r.bottom>innerHeight+1;}).map(n=>n.dataset.el);
  const art=Array.from(document.querySelectorAll('[data-layer="artwork"]')).map(n=>{const r=n.getBoundingClientRect();return {id:n.dataset.el,box:{x:r.x,y:r.y,w:r.width,h:r.height},opacity:parseFloat(getComputedStyle(n).opacity)};});
  return {elements:out,fit_boxes:boxes,collisions:coll,outside:outside,clipped:clipped,artwork:art,viewport:{w:innerWidth,h:innerHeight},fonts_ready:document.fonts.status};},
 show(shot){const root=document.documentElement;root.classList.toggle('transparent',!!shot.transparent);
  const nodes=Array.from(document.querySelectorAll('[data-layer]'));
  if(shot.element){const t=document.querySelector('[data-el="'+shot.element+'"]');nodes.forEach(n=>{n.style.visibility='hidden';});
   if(!t)return {box:null};t.style.visibility='visible';t.querySelectorAll('[data-layer]').forEach(n=>{n.style.visibility='visible';});
   progress(shot.progress==null?1:shot.progress);const r=t.getBoundingClientRect();const pad=Math.ceil(Math.max(6,r.height*0.06));
   return {box:{x:r.x-pad,y:r.y-pad,w:r.width+2*pad,h:r.height+2*pad}};}
  nodes.forEach(n=>{n.style.visibility=(!shot.layers||shot.layers.includes(n.dataset.layer))?'visible':'hidden';});
  progress(shot.progress==null?1:shot.progress);
  if(shot.clip_element){const t=document.querySelector('[data-el="'+shot.clip_element+'"]');if(!t)return {box:null};
   const r=t.getBoundingClientRect();return {box:{x:r.x,y:r.y,w:r.width,h:r.height}};}
  return {box:null};}
};})();
"""


# ---- helpers ----------------------------------------------------------------------------------------------------
def _u(s: PageSpec) -> float:
    return min(s.width, s.height) / 1080.0


def _aspect(s: PageSpec) -> str:
    r = s.width / s.height
    return "9:16" if r < 0.7 else "4:5" if r < 0.9 else "1:1" if r < 1.2 else "16:9"


def _px(v: float) -> str:
    return f"{round(v, 1)}px"


def _size(s: PageSpec, lv: Any) -> float:
    k = {"9:16": 1.12, "4:5": 1.04, "1:1": 1.0, "16:9": 0.96}[_aspect(s)] if lv.role in (
        "display", "headline", "figure") else 1.0
    if s.thumb and lv.role in ("display", "headline", "figure"):
        k *= 1.45  # read at thumbnail size in a feed
    if s.video and lv.role in ("body", "caption"):
        k *= 1.12  # video text is read at speed: bigger supporting copy
    return lv.size_px * _u(s) * k


def _line_px(s: PageSpec, role: str) -> float:
    """Line height in px of a type role at this frame (layout boxes sized to the copy they hold)."""
    lv = next(x for x in s.scale.levels if x.role == role)
    return _size(s, lv) * lv.line_height


def _type_css(s: PageSpec) -> str:
    out = []
    for lv in s.scale.levels:
        size = _size(s, lv)
        num = "font-variant-numeric:tabular-nums lining-nums;" if lv.numerals == "tabular" else ""
        case = "text-transform:uppercase;" if lv.case == "upper" else ""
        out.append(f".{lv.role}{{font-size:{_px(size)};font-weight:{lv.weight};line-height:{lv.line_height};"
                   f"letter-spacing:{lv.tracking_em}em;{num}{case}}}")
    return "\n".join(out)


def _t(el: str, role: str, text: str, *, cls: str = "", max_lines: int | None = None, fit: bool = True,
       tag: str = "div", style: str = "", layer: str = "typography", inner: str | None = None) -> str:
    if not text and inner is None:
        return ""
    ml = f' data-max-lines="{max_lines}"' if max_lines else ""
    ft = " data-fit" if fit else ""
    st = f' style="{style}"' if style else ""
    body = inner if inner is not None else E(text)
    classes = f"{role} {cls}".strip()
    return (f'<{tag} class="{classes}" data-layer="{layer}" data-el="{el}" data-role="{role}" data-text="1"'
            f'{ml}{ft}{st}>{body}</{tag}>')


def _headline_html(text: str, highlight: str) -> str:
    if highlight and highlight in text:
        a, b = text.split(highlight, 1)
        return f"{E(a)}<mark>{E(highlight)}</mark>{E(b)}"
    return E(text)


def _box(x: float, y: float, w: float, h: float) -> str:
    return f"left:{_px(x)};top:{_px(y)};width:{_px(max(1, w))};height:{_px(max(1, h))};"


def _artwork(s: PageSpec, x: float, y: float, w: float, h: float, *, radius: float = 0, opacity: float = 1.0,
             el: str = "artwork") -> str:
    if not s.artwork_svg:
        return ""
    r = f"border-radius:{_px(radius)};" if radius else ""
    return (f'<div class="art" data-layer="artwork" data-el="{el}" style="{_box(x, y, w, h)}{r}opacity:{opacity}">'
            f'{s.artwork_svg}</div>')


def overlay_opacity(p: Palette, *, tones: tuple[str, ...] = (), display_min: float = 3.0, body_min: float = 4.5
                    ) -> float:
    """Largest artwork opacity (0.15..1, 0.05 steps) at which the display ink keeps ``display_min`` and the body ink
    ``body_min`` against every artwork tone blended over the background. Used where text sits on artwork.
    ``tones``: the measured colours of a provider image, which can be anything: it may fade out completely (0)."""
    floor = 0.0 if tones else 0.15
    tones = tones or (*p.artwork, p.accent)
    a = 1.0
    while a > floor + 1e-9:
        blended = [mix(p.background, t, a) for t in tones]
        if (min(contrast(p.display, b) for b in blended) >= display_min
                and min(contrast(p.ink, b) for b in blended) >= body_min):
            return round(a, 2)
        a -= 0.05
    return floor


def _chart(s: PageSpec, x: float, y: float, w: float, h: float) -> str:
    if not s.chart_svg:
        return ""
    return f'<div class="chart" data-layer="chart" data-el="chart" style="{_box(x, y, w, h)}">{s.chart_svg}</div>'


def _footer(s: PageSpec, x: float, y: float, w: float, h: float) -> str:
    u = _u(s)
    parts = []
    if s.disclaimer:
        parts.append(_t("disclaimer", "disclaimer", s.disclaimer, max_lines=3, style="flex:1 1 auto;min-width:0"))
    side = []
    if s.counter:
        side.append(f'<div class="label counter" data-layer="furniture" data-el="counter" data-text="1">'
                    f'{E(s.counter)}</div>')
    if s.badge:
        side.append(f'<div class="badge" data-layer="furniture" data-el="badge" data-text="1">{E(s.badge)}</div>')
    src = (f'<div class="caption source" data-layer="furniture" data-el="source" data-text="1" data-fit '
           f'data-max-lines="2">{E(s.source_line)}</div>') if s.source_line else ""
    return (f'<div class="footer" data-fit-box="footer" style="{_box(x, y, w, h)}">'
            f'<div class="rule" data-layer="surface" data-el="footer_rule"></div>{src}'
            f'<div class="footrow">{"".join(parts)}<div class="footside" style="gap:{_px(14 * u)}">'
            f'{"".join(side)}</div></div></div>')


def _kicker(s: PageSpec, el: str = "kicker") -> str:
    if not s.kicker:
        return ""
    # the measured element carries the label size itself (a bare div would report the browser default 16 px)
    return (f'<div class="kick label" data-layer="typography" data-el="{el}" data-role="label" data-text="1">'
            f'<span class="kbar" data-layer="surface" data-el="{el}_bar"></span>'
            f'<span class="label">{E(s.kicker)}</span></div>')


def _points(s: PageSpec, items: list[str], el: str, *, numbered: bool = True, max_lines: int = 3) -> str:
    out = []
    for i, p in enumerate(items):
        num = (f'<span class="pnum label" data-layer="typography" data-el="{el}_n{i + 1}">{i + 1:02d}</span>'
               if numbered else '<span class="pdot" data-layer="surface"></span>')
        out.append(f'<div class="point body" data-layer="typography" data-el="{el}_{i + 1}" data-text="1" data-fit '
                   f'data-max-lines="{max_lines}">{num}<span>{E(p)}</span></div>')
    return f'<div class="points">{"".join(out)}</div>'


def _check_svg(size: float) -> str:
    return (f'<svg width="{size:.0f}" height="{size:.0f}" viewBox="0 0 24 24" aria-hidden="true">'
            '<circle cx="12" cy="12" r="11" fill="var(--accent)"/>'
            '<path d="M7 12.5l3.2 3.2L17.5 8.5" fill="none" stroke="var(--on-accent)" stroke-width="2.4" '
            'stroke-linecap="round" stroke-linejoin="round"/></svg>')


# ---- families ---------------------------------------------------------------------------------------------------
def _zones(s: PageSpec) -> dict[str, float]:
    u = _u(s)
    sf = s.safe
    x0, y0 = float(sf["left_px"]), float(sf["top_px"])
    x1, y1 = float(s.width - sf["right_px"]), float(s.height - sf["bottom_px"])
    fh = (146 if s.disclaimer and s.source_line else 104 if s.disclaimer else 60) * u * (1.1 if s.video else 1)
    return {"x0": x0, "y0": y0, "x1": x1, "y1": y1, "w": x1 - x0, "h": y1 - y0, "fh": fh, "gap": 36 * u,
            "cy1": y1 - fh - 28 * u}


def _foot(s: PageSpec, z: dict[str, float], x: float, w: float) -> str:
    """Footer anchored to the safe bottom; taller in a narrow column (the fine print wraps more)."""
    k = 1.0 if w >= s.width * 0.62 else 1.5
    fh = z["fh"] * k
    return _footer(s, x, z["y1"] - fh, w, fh)


def _foot_top(s: PageSpec, z: dict[str, float], w: float) -> float:
    k = 1.0 if w >= s.width * 0.62 else 1.5
    return z["y1"] - z["fh"] * k - 28 * _u(s)


def _head_h(s: PageSpec, *, w: float = 0.0, room: float = 0.0) -> float:
    """Head box height. A thumbnail's headline is boosted (one message, read at feed size): its box is sized from
    the copy (estimated lines, see ``_est_lines``), capped at half the ``room`` below the head so the rest keeps its
    space."""
    base = {"9:16": 300, "4:5": 236, "1:1": 214, "16:9": 200}[_aspect(s)] * _u(s)
    if not s.thumb or w <= 0 or room <= 0:
        return base
    n = min(_est_lines(s.headline, _size(s, s.scale.level("headline")), w), s.max_lines.get("headline", 3))
    need = ((_line_px(s, "label") + 16 * _u(s)) if s.kicker else 0.0) + n * _line_px(s, "headline")
    return max(base, min(need * 1.08, room * 0.5))


def _head(s: PageSpec, x: float, y: float, w: float, h: float, *, role: str = "headline", lines: int = 3) -> str:
    u = _u(s)
    return (f'<div class="col" data-fit-box="head" style="{_box(x, y, w, h)}justify-content:flex-start;'
            f'gap:{_px(16 * u)}">{_kicker(s)}'
            f'{_t("headline", role, s.headline, max_lines=s.max_lines.get("headline", lines), inner=_headline_html(s.headline, s.highlight))}'
            f'</div>')


def _editorial(s: PageSpec, z: dict[str, float]) -> str:
    u, W, H = _u(s), s.width, s.height
    comp = s.composition
    if _aspect(s) == "9:16":
        comp = "art_top"
    if comp == "art_top":
        ah = H * (0.38 if _aspect(s) == "9:16" else 0.34)
        art = _artwork(s, 0, 0, W, ah)
        tx, tw = z["x0"], z["w"]
        ty = max(z["y0"], ah + z["gap"])
    else:
        aw = W * (0.40 if _aspect(s) != "16:9" else 0.42)
        art = _artwork(s, W - aw if comp == "art_right" else 0, 0, aw, _foot_top(s, z, z["w"]))
        tx = z["x0"] if comp == "art_right" else aw + z["gap"] * 1.4
        tw = (W - aw - z["gap"] * 1.4 - z["x0"]) if comp == "art_right" else (z["x1"] - tx)
        ty = z["y0"]
    fy = _foot_top(s, z, z["w"])
    pts = _points(s, s.points[:3], "point", max_lines=3) if s.points else ""
    text = (f'<div class="col" data-fit-box="text" style="{_box(tx, ty, tw, fy - ty)}justify-content:space-between;'
            f'gap:{_px(28 * u)}"><div class="grp" style="gap:{_px(24 * u)}">{_kicker(s)}'
            f'{_t("headline", "display", s.headline, max_lines=s.max_lines.get("headline", 4), inner=_headline_html(s.headline, s.highlight))}'
            f'{_t("body", "body", s.body, cls="muted", max_lines=4)}</div>{pts}</div>')
    return art + text + _foot(s, z, z["x0"], z["w"])


def _data_hero(s: PageSpec, z: dict[str, float]) -> str:
    u, W, H = _u(s), s.width, s.height
    comp = s.composition
    asp = _aspect(s)
    if comp == "figure_left" and asp in ("9:16", "4:5"):
        comp = "figure_top"
    mirror = False
    if asp == "16:9":
        mirror = comp == "chart_first"
        comp = "figure_left"
    fig = (f'<div class="figwrap" data-layer="typography" data-el="figure_block">'
           f'{_t("figure", "figure", s.figure, max_lines=1, fit=True)}'
           f'{_t("figure_label", "subhead", s.figure_label, max_lines=2)}</div>')
    head = _t("headline", "headline", s.headline, max_lines=3, inner=_headline_html(s.headline, s.highlight))
    cap = _t("figure_caption", "body", s.figure_caption, cls="muted", max_lines=3)
    fy = _foot_top(s, z, z["w"])
    if comp == "figure_left":
        spine = (_artwork(s, W - max(8.0, z["x0"] - 18 * u), 0, max(8.0, z["x0"] - 18 * u), H) if mirror
                 else _artwork(s, 0, 0, max(8.0, z["x0"] - 18 * u), H))
        lw = z["w"] * 0.42
        cw = z["w"] - lw - z["gap"] * 1.5
        lx, cx = (z["x0"] + cw + z["gap"] * 1.5, z["x0"]) if mirror else (z["x0"], z["x0"] + lw + z["gap"] * 1.5)
        col = (f'<div class="col" data-fit-box="text" style="{_box(lx, z["y0"], lw, fy - z["y0"])}'
               f'justify-content:center;gap:{_px(22 * u)}">{_kicker(s)}{head}{fig}{cap}</div>')
        ch = _chart(s, cx, z["y0"] + 40 * u, cw, fy - z["y0"] - 60 * u)
        return spine + col + ch + _foot(s, z, z["x0"], z["w"])
    band = H * (0.10 if asp != "16:9" else 0.14)
    art = _artwork(s, 0, 0, W, band)
    top = max(z["y0"], band + 34 * u)
    total = fy - top
    th = total * (0.50 if asp != "16:9" else 0.56)
    if comp == "chart_first":
        ch = _chart(s, z["x0"], top, z["w"], total - th - z["gap"])
        col = (f'<div class="col" data-fit-box="text" style="{_box(z["x0"], fy - th, z["w"], th)}'
               f'justify-content:flex-end;gap:{_px(18 * u)}">{_kicker(s)}{head}{fig}{cap}</div>')
    else:
        col = (f'<div class="col" data-fit-box="text" style="{_box(z["x0"], top, z["w"], th)}'
               f'justify-content:flex-start;gap:{_px(18 * u)}">{_kicker(s)}{head}{fig}{cap}</div>')
        ch = _chart(s, z["x0"], top + th + z["gap"], z["w"], total - th - z["gap"])
    return art + col + ch + _foot(s, z, z["x0"], z["w"])


def _est_lines(text: str, font_px: float, width: float, em: float = 0.56) -> int:
    """Estimated wrapped line count of ``text`` at ``font_px`` in ``width`` (greedy word wrap at a conservative
    average glyph advance). Only sizes a layout box: the page's fit pass still measures the real lines."""
    if not text or font_px <= 0 or width <= 0:
        return 0
    per_line = max(1.0, width / (font_px * em))
    lines, cur = 1, 0.0
    for word in text.split():
        add = len(word) + (1 if cur else 0)
        if cur and cur + add > per_line:
            lines, cur = lines + 1, float(len(word))
        else:
            cur += add
    return lines


def _poster_need(s: PageSpec, w: float, big: float) -> float:
    """Estimated height of the poster text column at full type size: kicker, headline, accent rule, subhead, gaps."""
    u, gap = _u(s), 30 * _u(s)
    lines = min(_est_lines(s.headline, big, w), s.max_lines.get("headline", 5))
    need = lines * big * s.scale.level("display").line_height
    need += gap + 10 * u  # accent rule
    if s.kicker:
        need += _line_px(s, "label") + gap
    if s.body:
        sub = s.scale.level("subhead")
        need += gap + min(_est_lines(s.body, _size(s, sub), w, em=0.52), 3) * _line_px(s, "subhead")
    return need * 1.08  # measured lines run a little taller than the estimate


def _poster(s: PageSpec, z: dict[str, float]) -> str:
    u, W, H = _u(s), s.width, s.height
    comp = s.composition
    asp = _aspect(s)
    m = min(W, H)
    op = overlay_opacity(s.palette, tones=s.artwork_tones)
    big = s.scale.level("display").size_px * u * (1.3 if asp == "9:16" else 1.18)
    ty_od = 0.0
    if comp == "centered_axis":
        d = W * 1.25
        art = (f'<div class="art arch" data-layer="artwork" data-el="artwork" style="{_box((W - d) / 2, H - d * 0.42, d, d)}'
               f'border-radius:50%;opacity:{op}">{s.artwork_svg}</div>') if s.artwork_svg else ""
    elif comp == "offset_diagonal":  # wide and square frames: a shorter art block leaves the headline its room
        # the text column is sized from its copy: a 9:16 video's safe zone (platform UI at the top and bottom) leaves
        # too little height under a fixed art block, so the column moves up and the art block ends one gap above it
        # (the art may run into the unsafe top margin: it carries no information)
        ty0 = z["y0"] + H * (0.42 if asp in ("9:16", "4:5") else 0.28)
        ty_od = max(z["y0"], min(ty0, _foot_top(s, z, z["w"]) - _poster_need(s, z["w"], big)))
        art_h = H * (0.5 if asp in ("9:16", "4:5") else 0.36)
        if ty_od < ty0:
            art_h = min(art_h, ty_od - z["gap"] + H * 0.06)
        art = _artwork(s, W * 0.52, -H * 0.06, W * 0.62, art_h, radius=m * 0.06)
    else:
        ftop = _foot_top(s, z, z["w"])
        d = min(m * 0.9, ftop * 0.92)
        art = (f'<div class="art" data-layer="artwork" data-el="artwork" style="{_box(W - d * 0.74, ftop - d - 12 * u, d, d)}'
               f'border-radius:50%;opacity:{op}">{s.artwork_svg}</div>') if s.artwork_svg else ""
    align = "center" if comp == "centered_axis" else "flex-start"
    talign = "center" if comp == "centered_axis" else "left"
    head = _t("headline", "display", s.headline, max_lines=s.max_lines.get("headline", 5),
              inner=_headline_html(s.headline, s.highlight), style=f"text-align:{talign};font-size:{_px(big)}")
    sub = _t("body", "subhead", s.body, max_lines=3, style=f"text-align:{talign}")
    if comp == "offset_diagonal":
        ty, th = ty_od, _foot_top(s, z, z["w"]) - ty_od
        just = "flex-end"
    elif comp == "centered_axis":
        ty, th = z["y0"] + 20 * u, H * 0.52 - z["y0"]
        just = "center"
    else:
        ty, th = z["y0"], H * (0.58 if asp != "16:9" else 0.66) - z["y0"]
        just = "flex-start"
    tw = z["w"] if comp != "stacked_left" or asp == "9:16" else z["w"] * 0.92
    col = (f'<div class="col" data-fit-box="text" style="{_box(z["x0"], ty, tw, th)}'
           f'justify-content:{just};align-items:{align};gap:{_px(30 * u)}">{_kicker(s)}{head}'
           f'<div class="accentrule" data-layer="surface" data-el="poster_rule"></div>{sub}</div>')
    return art + col + _foot(s, z, z["x0"], z["w"])


def _framework(s: PageSpec, z: dict[str, float]) -> str:
    u, W, H = _u(s), s.width, s.height
    comp = s.composition
    asp = _aspect(s)
    cells = s.cells[:4] or [Cell(title=p) for p in s.points[:4]]
    n = len(cells)
    band = H * (0.10 if asp == "1:1" else 0.15 if asp != "16:9" else 0.2)
    art = _artwork(s, 0, 0, W, band)
    hy = max(z["y0"], band + 30 * u)
    hh = _head_h(s, w=z["w"], room=_foot_top(s, z, z["w"]) - hy)
    head = _head(s, z["x0"], hy, z["w"], hh)
    gy = hy + hh + 18 * u
    gh = _foot_top(s, z, z["w"]) - gy
    if comp == "steps_horizontal" and (asp in ("9:16", "4:5") or (asp == "1:1" and n > 3)):
        comp = "steps_vertical" if asp != "1:1" else "grid_2x2"
    if comp == "grid_2x2" and (n == 3 or asp == "9:16"):
        comp = "steps_vertical"
    if comp == "steps_vertical" and asp == "16:9" and n > 2:  # a wide frame is too low for three or four stacked rows
        comp = "grid_2x2" if n == 4 else "steps_horizontal"
    if comp == "grid_2x2":
        cols, rows = 2, (n + 1) // 2
    elif comp == "steps_horizontal":
        cols, rows = n, 1
    else:
        cols, rows = 1, n
    g = 22 * u
    cw, chh = (z["w"] - g * (cols - 1)) / cols, (gh - g * (rows - 1)) / rows
    out = []
    tl = 2 if (cols > 1 and asp in ("1:1", "16:9")) else 3  # grid cells in wide frames: two lines of support
    for i, c in enumerate(cells):
        cx, cy = z["x0"] + (i % cols) * (cw + g), gy + (i // cols) * (chh + g)
        row = cols == 1
        num = f'<div class="cellnum label" data-layer="typography" data-el="cell_{i + 1}_num">{i + 1:02d}</div>'
        title = _t(f"cell_{i + 1}_title", "subhead", c.title, max_lines=2)
        if row:
            inner = (f'<div class="cellin" data-fit-box="cell_{i + 1}" style="justify-content:center;'
                     f'flex-direction:row;align-items:center">{num}<div class="grp" style="gap:{_px(6 * u)};'
                     f'flex:1 1 auto;min-width:0">{title}'
                     f'{_t(f"cell_{i + 1}_text", "caption", c.text, cls="sinkc", max_lines=2)}</div></div>')
        else:  # the step number sits on the title line, so the copy keeps its size in a compact grid
            inner = (f'<div class="cellin" data-fit-box="cell_{i + 1}" style="justify-content:flex-start;'
                     f'flex-direction:column;align-items:stretch"><div class="grp" style="gap:{_px(10 * u)}">'
                     f'<div class="ctl" style="display:flex;gap:{_px(14 * u)};align-items:baseline">{num}{title}</div>'
                     f'{_t(f"cell_{i + 1}_text", "caption", c.text, cls="sinkc", max_lines=tl)}</div></div>')
        out.append(f'<div class="cell{" cellrow" if row else ""}" data-layer="surface" data-el="cell_{i + 1}" '
                   f'style="{_box(cx, cy, cw, chh)}">{inner}</div>')
    return art + head + "".join(out) + _foot(s, z, z["x0"], z["w"])


def _corner_art(s: PageSpec, w_frac: float, h_frac: float) -> tuple[str, float, float]:
    """Top-right artwork block; returns (html, its left edge, its bottom edge) so text can avoid it."""
    W, H = s.width, s.height
    ax, ah = W * (1 - w_frac), H * h_frac
    if s.presenter and ah <= s.safe["top_px"]:  # above the content zone (behind the presenter window): no text clash
        return _artwork(s, ax, 0, W * w_frac, ah, radius=0), W, ah
    return _artwork(s, ax, 0, W * w_frac, ah, radius=0), ax, ah


def _comparison(s: PageSpec, z: dict[str, float]) -> str:
    u, W = _u(s), s.width
    comp = s.composition
    asp = _aspect(s)
    if comp == "columns" and asp == "9:16":
        comp = "rows"
    art, ax, ab = _corner_art(s, 0.26, 0.17 if asp != "16:9" else 0.24)
    hw = min(z["w"], ax - z["gap"] - z["x0"])
    hh = max(ab - z["y0"], _head_h(s, w=hw, room=_foot_top(s, z, z["w"]) - z["y0"]))
    head = _head(s, z["x0"], z["y0"], hw, hh)
    top = z["y0"] + hh + 24 * u
    fy = _foot_top(s, z, z["w"])
    vlines = 3 if len(s.body) > 90 else 2
    vbox = (_line_px(s, "body") * vlines + 10 * u) if s.body else 0.0
    vh = (fy - top) - (vbox + 18 * u if s.body else 0)
    sides = s.sides[:2]
    out = []
    g = 26 * u
    # balance: the larger side gets the wider column (58/42), so the weight of the comparison is visible
    wa = 0.5
    if comp == "balance" and len(sides) == 2:
        ra, rb = (sides[0].ratio or 1.0), (sides[1].ratio or 1.0)
        wa = 0.58 if ra >= rb else 0.42
    for i, sd in enumerate(sides):
        if comp == "rows":
            bx, by, bw, bh = z["x0"], top + i * (vh / 2 + g / 2), z["w"], vh / 2 - g / 2
        else:
            share = wa if i == 0 else 1 - wa
            bw = (z["w"] - g) * share
            bx, by, bh = (z["x0"] if i == 0 else z["x0"] + (z["w"] - g) * wa + g), top, vh
        cls = "side sideA" if i == 0 else "side sideB"
        prole = "caption" if sd.figure else "body"
        pts = "".join(f'<div class="{prole} sinkc sidept" data-layer="typography" data-el="side{i + 1}_p{k + 1}" '
                      f'data-text="1" data-fit data-max-lines="2">{E(p)}</div>' for k, p in enumerate(sd.points[:3]))
        bar = ""
        if sd.ratio is not None and 0 < sd.ratio <= 1:
            horiz = comp == "rows"
            dim = (f"width:calc(var(--p) * {sd.ratio * 100:.2f}%);height:100%" if horiz
                   else f"height:calc(var(--p) * {sd.ratio * 100:.2f}%);width:100%")
            bar = (f'<div class="sbarwrap{" h" if horiz else ""}" data-layer="chart" data-el="side{i + 1}_bar">'
                   f'<div class="sbar{" sbarB" if i else ""}" style="{dim}"></div></div>')
        just = "space-between" if bar else "flex-start"
        out.append(f'<div class="{cls}" data-layer="surface" data-el="side_{i + 1}" style="{_box(bx, by, bw, bh)}">'
                   f'<div class="cellin" data-fit-box="side_{i + 1}" style="justify-content:{just};gap:{_px(18 * u)}">'
                   f'{_t(f"side{i + 1}_label", "label", sd.label, max_lines=2)}{bar}'
                   f'<div class="grp" style="gap:{_px(10 * u)}">'
                   f'{_t(f"side{i + 1}_figure", "headline", sd.figure, cls="sidefig", max_lines=1)}'
                   f'{_t(f"side{i + 1}_caption", "caption", sd.caption, cls="sinkc", max_lines=3)}{pts}</div></div></div>')
    vs = ""
    if len(sides) == 2:
        d = 92 * u
        cx = z["x0"] + z["w"] / 2 if comp == "rows" else z["x0"] + (z["w"] - g) * wa + g / 2
        vx, vy = cx - d / 2, top + vh / 2 - d / 2
        vs = (f'<div class="vs" data-layer="surface" data-el="vs" style="{_box(vx, vy, d, d)}">'
              f'<span class="label" data-layer="typography" data-el="vs_t">vs</span></div>')
    verdict = ""
    if s.body:
        verdict = (f'<div class="col" data-fit-box="verdict" style="{_box(z["x0"], fy - vbox, z["w"], vbox)}'
                   f'justify-content:center">{_t("body", "body", s.body, max_lines=vlines)}</div>')
    return art + head + "".join(out) + vs + verdict + _foot(s, z, z["x0"], z["w"])


def _myth_fact(s: PageSpec, z: dict[str, float]) -> str:
    u = _u(s)
    comp = s.composition
    asp = _aspect(s)
    if comp == "side_by_side" and asp in ("9:16", "4:5"):
        comp = "stacked"
    art, ax, ab = _corner_art(s, 0.24, 0.16 if asp != "16:9" else 0.22)
    hw = min(z["w"], ax - z["gap"] - z["x0"])
    hh = max(ab - z["y0"], _head_h(s, w=hw, room=_foot_top(s, z, z["w"]) - z["y0"]))
    head = _head(s, z["x0"], z["y0"], hw, hh, lines=3)
    top = z["y0"] + hh + 24 * u
    avail = _foot_top(s, z, z["w"]) - top
    g = 24 * u
    if comp == "stacked":
        mb = (z["x0"], top, z["w"], avail * 0.34)
        fb = (z["x0"], top + avail * 0.34 + g, z["w"], avail * 0.66 - g)
    else:
        mb = (z["x0"], top, z["w"] * 0.42, avail)
        fb = (z["x0"] + z["w"] * 0.42 + g, top, z["w"] * 0.58 - g, avail)
    myth = (f'<div class="myth" data-layer="surface" data-el="myth_box" style="{_box(*mb)}">'
            f'<div class="cellin" data-fit-box="myth" style="justify-content:center">'
            f'{_t("myth_label", "label", "Myth", max_lines=1)}'
            f'{_t("myth", "subhead", s.myth, cls="struck", max_lines=4)}</div></div>')
    fact = (f'<div class="fact" data-layer="surface" data-el="fact_box" style="{_box(*fb)}">'
            f'<div class="cellin" data-fit-box="fact" style="justify-content:center">'
            f'{_t("fact_label", "label", "Fact", max_lines=1)}'
            f'{_t("fact", "headline", s.fact, cls="sinkh", max_lines=5)}'
            f'{_t("body", "body", s.body, cls="sinkc", max_lines=4)}</div></div>')
    return art + head + myth + fact + _foot(s, z, z["x0"], z["w"])


def _checklist(s: PageSpec, z: dict[str, float]) -> str:
    u, W, H = _u(s), s.width, s.height
    comp = s.composition
    asp = _aspect(s)
    items = s.points[:6]
    side = comp == "rail_left" and asp != "9:16"
    if side:
        aw = W * 0.30
        art = _artwork(s, W - aw, 0, aw, _foot_top(s, z, z["w"]))
        x0, w, y0 = z["x0"], W - aw - z["gap"] * 1.4 - z["x0"], z["y0"]
    else:
        art = _artwork(s, 0, 0, W, H * 0.18)
        x0, w, y0 = z["x0"], z["w"], max(z["y0"], H * 0.18 + 30 * u)
    cs = 44 * u
    rows = "".join(
        f'<div class="crow body" data-layer="typography" data-el="item_{i + 1}" data-text="1" data-fit '
        f'data-max-lines="2"><span class="cmark" data-layer="surface">{_check_svg(cs)}</span><span>{E(t)}</span></div>'
        for i, t in enumerate(items))
    fy = _foot_top(s, z, z["w"])
    spread = "space-between" if len(items) > 3 else "flex-start"  # a short list follows its headline
    col = (f'<div class="col" data-fit-box="text" style="{_box(x0, y0, w, fy - y0)}justify-content:{spread};'
           f'gap:{_px((26 if len(items) > 3 else 56) * u)}"><div class="grp" style="gap:{_px(16 * u)}">{_kicker(s)}'
           f'{_t("headline", "headline", s.headline, max_lines=3, inner=_headline_html(s.headline, s.highlight))}</div>'
           f'<div class="clist" data-layer="surface" data-el="checklist">{rows}</div>'
           f'{_t("body", "caption", s.body, cls="muted", max_lines=2)}</div>')
    return art + col + _foot(s, z, z["x0"], z["w"])


def _timeline(s: PageSpec, z: dict[str, float]) -> str:
    u = _u(s)
    asp = _aspect(s)
    comp = "horizontal_track" if asp in ("16:9", "1:1") and s.composition == "horizontal_track" else "vertical_track"
    art, ax, ab = _corner_art(s, 0.26, 0.16 if asp != "16:9" else 0.22)
    hw = min(z["w"], ax - z["gap"] - z["x0"])
    hh = max(ab - z["y0"], _head_h(s, w=hw, room=_foot_top(s, z, z["w"]) - z["y0"]))
    head = _head(s, z["x0"], z["y0"], hw, hh)
    ms = s.milestones[:5 if comp == "horizontal_track" else 6]
    n = max(1, len(ms))
    top = z["y0"] + hh + 40 * u
    fy = _foot_top(s, z, z["w"])
    bottom = fy - (96 * u if s.body else 0)
    out = []
    nd = 28 * u
    if comp == "horizontal_track":
        ty = top + (bottom - top) * 0.5
        out.append(f'<div class="track" data-layer="surface" data-el="track" '
                   f'style="{_box(z["x0"], ty - 3 * u, z["w"], 6 * u)}"></div>')
        bw = min(z["w"] / 2, 1.7 * z["w"] / n)
        for i, (lab, val) in enumerate(ms):
            cx = z["x0"] + nd / 2 + (z["w"] - nd) * (i / (n - 1) if n > 1 else 0.5)
            out.append(f'<div class="node{" nodeEnd" if i == n - 1 else ""}" data-layer="surface" '
                       f'data-el="node_{i + 1}" style="{_box(cx - nd / 2, ty - nd / 2, nd, nd)}"></div>')
            bx = min(max(z["x0"], cx - bw / 2), z["x1"] - bw)
            up = i % 2 == 0
            by = ty - 150 * u if up else ty + 36 * u
            out.append(f'<div class="ms" data-fit-box="ms_{i + 1}" style="{_box(bx, by, bw, 114 * u)}'
                       f'justify-content:{"flex-end" if up else "flex-start"}">'
                       f'{_t(f"ms{i + 1}_val", "headline", val, cls="msval", max_lines=1)}'
                       f'{_t(f"ms{i + 1}_lab", "label", lab, max_lines=1)}</div>')
    else:
        tx = z["x0"] + 18 * u
        out.append(f'<div class="track" data-layer="surface" data-el="track" '
                   f'style="{_box(tx - 3 * u, top, 6 * u, bottom - top)}"></div>')
        rh = min(110 * u, (bottom - top) / max(1, n))
        for i, (lab, val) in enumerate(ms):
            cy = top + rh / 2 + (bottom - top - rh) * (i / (n - 1) if n > 1 else 0.5)
            out.append(f'<div class="node{" nodeEnd" if i == n - 1 else ""}" data-layer="surface" '
                       f'data-el="node_{i + 1}" style="{_box(tx - nd / 2, cy - nd / 2, nd, nd)}"></div>')
            out.append(f'<div class="ms row" data-fit-box="ms_{i + 1}" '
                       f'style="{_box(tx + 56 * u, cy - rh / 2, z["w"] - 80 * u, rh)}">'
                       f'{_t(f"ms{i + 1}_lab", "label", lab, max_lines=1, style="min-width:24%")}'
                       f'{_t(f"ms{i + 1}_val", "headline", val, cls="msval", max_lines=1)}</div>')
    verdict = ""
    if s.body:
        verdict = (f'<div class="col" data-fit-box="verdict" style="{_box(z["x0"], bottom + 12 * u, z["w"], 84 * u)}'
                   f'justify-content:center">{_t("body", "body", s.body, cls="muted", max_lines=2)}</div>')
    return art + head + "".join(out) + verdict + _foot(s, z, z["x0"], z["w"])


def _presenter_card(s: PageSpec, z: dict[str, float]) -> str:
    """A vertical presenter scene: the presenter window sits on an artwork stage at the top; one card below it carries
    the kicker, the headline and ONE supporting element of the unit (the presenter speaks the explanation)."""
    u, W = _u(s), s.width
    p = s.presenter or {"x": 0, "y": 0, "w": 0, "h": 0}
    art = _artwork(s, 0, 0, W, p["y"] + p["h"] * 0.62, opacity=0.9)
    fy = _foot_top(s, z, z["w"])
    parts = [_kicker(s), _t("headline", "headline", s.headline, max_lines=s.max_lines.get("headline", 3),
                            inner=_headline_html(s.headline, s.highlight))]
    if s.figure:
        parts.append(f'<div class="figwrap">{_t("figure", "figure", s.figure, max_lines=1)}'
                     f'{_t("figure_label", "body", s.figure_label, max_lines=2)}</div>')
    elif s.myth or s.fact:
        parts.append(f'<div class="pcard" data-layer="surface" data-el="mf_box"><div class="grp" '
                     f'style="gap:{_px(10 * u)}">{_t("myth_label", "label", "Myth", max_lines=1)}'
                     f'{_t("myth", "body", s.myth, cls="struck sinkc", max_lines=3)}'
                     f'{_t("fact_label", "label", "Fact", max_lines=1, style=f"margin-top:{_px(12 * u)}")}'
                     f'{_t("fact", "subhead", s.fact, cls="sinkh", max_lines=4)}</div></div>')
    elif s.milestones:
        chips = "".join(f'<div class="pchip" data-layer="surface" data-el="ms_{i + 1}">'
                        f'{_t(f"ms{i + 1}_val", "subhead", val, cls="msval", max_lines=1)}'
                        f'{_t(f"ms{i + 1}_lab", "label", lab, cls="sinkc", max_lines=1)}</div>'
                        for i, (lab, val) in enumerate(s.milestones[:4]))
        parts.append(f'<div class="pgrid">{chips}</div>')
    elif s.sides:
        chips = "".join(f'<div class="pchip{" pchipB" if i else ""}" data-layer="surface" data-el="side_{i + 1}">'
                        f'{_t(f"side{i + 1}_label", "label", sd.label, cls="sinkc", max_lines=2)}'
                        f'{_t(f"side{i + 1}_figure", "subhead", sd.figure, cls="msval", max_lines=1)}</div>'
                        for i, sd in enumerate(s.sides[:2]))
        parts.append(f'<div class="pgrid">{chips}</div>')
    elif s.cells:
        parts.append(_points(s, [c.title for c in s.cells[:4]], "cell", max_lines=2))
    elif s.points:
        cs = 40 * u
        parts.append('<div class="clist" data-layer="surface" data-el="checklist">' + "".join(
            f'<div class="crow body" data-layer="typography" data-el="item_{i + 1}" data-text="1" data-fit '
            f'data-max-lines="2"><span class="cmark" data-layer="surface">{_check_svg(cs)}</span><span>{E(t)}</span>'
            f'</div>' for i, t in enumerate(s.points[:3])) + "</div>")
    if s.body:
        parts.append(_t("body", "body", s.body, cls="muted", max_lines=3))
    col = (f'<div class="col" data-fit-box="text" style="{_box(z["x0"], z["y0"], z["w"], fy - z["y0"])}'
           f'justify-content:flex-start;gap:{_px(26 * u)}">{"".join(parts)}</div>')
    return art + col + _foot(s, z, z["x0"], z["w"])


_FAMILY = {"editorial_split": _editorial, "data_hero": _data_hero, "typographic_poster": _poster,
           "framework_grid": _framework, "comparison_split": _comparison, "myth_fact": _myth_fact,
           "checklist_card": _checklist, "timeline_flow": _timeline}


def _video_extras(s: PageSpec) -> str:
    out = []
    u = _u(s)
    if s.presenter:
        p = s.presenter
        out.append(f'<div class="pslot" data-layer="surface" data-el="presenter_frame" '
                   f'style="{_box(p["x"] - 6 * u, p["y"] - 6 * u, p["w"] + 12 * u, p["h"] + 12 * u)}"></div>')
    if s.lower_third:
        name, role = s.lower_third
        if s.presenter:  # inside the presenter window, bottom left (never over the layout's own text)
            p = s.presenter
            x, y, mw = p["x"] + 24 * u, p["y"] + p["h"] - 140 * u, p["w"] - 48 * u
        else:
            x, y, mw = s.safe["left_px"], s.height - s.safe["bottom_px"] - 300 * u, s.width * 0.7
        out.append(f'<div class="lt" data-layer="typography" data-el="lower_third" data-text="1" '
                   f'style="left:{_px(x)};top:{_px(y)};max-width:{_px(mw)}">'
                   f'<span class="ltbar" data-layer="surface"></span><span class="ltin">'
                   f'<span class="subhead">{E(name)}</span><span class="caption">{E(role)}</span></span></div>')
    return "".join(out)


def page_html(s: PageSpec) -> str:
    if s.family not in _FAMILY:
        raise ValueError(f"unknown layout family {s.family}")
    u = _u(s)
    p = s.palette
    css_vars = ";".join(f"{k}:{v}" for k, v in p.css_vars().items())
    z = _zones(s)
    family = _presenter_card if (s.video and s.presenter and _aspect(s) != "16:9") else _FAMILY[s.family]
    body = family(s, z) + (_video_extras(s) if s.video else "")
    if not s.video and s.artwork_svg and s.safe["bottom_px"] > 0.15 * s.height:
        bh = s.safe["bottom_px"] * 0.72
        body += _artwork(s, 0, s.height - bh, s.width, bh, opacity=0.9, el="artwork_base")
    radius = 26 * u
    css = f"""
{s.fonts.css()}
:root{{{css_vars};--p:1}}
*{{box-sizing:border-box;margin:0;padding:0}}
html,body{{width:{s.width}px;height:{s.height}px;overflow:hidden;background:var(--bg);
 -webkit-font-smoothing:antialiased;text-rendering:geometricPrecision}}
html.transparent,html.transparent body{{background:transparent}}
body{{position:relative;font-family:{font_stack()};color:var(--ink);font-kerning:normal;
 font-feature-settings:"kern" 1,"liga" 1;hyphens:manual;overflow-wrap:break-word}}
.bg{{position:absolute;inset:0;background:var(--bg)}}
.art{{position:absolute;overflow:hidden}} .art svg{{display:block;width:100%;height:100%}}
.chart{{position:absolute}} .chart svg{{display:block;width:100%;height:100%;overflow:visible}}
.col{{position:absolute;display:flex;flex-direction:column;overflow:hidden}}
[data-fit-box]>*,.cellin>*,.grp>*,.points>*,.clist>*{{flex-shrink:0}}
.display,.headline{{color:var(--display);text-wrap:balance}}
.figure{{color:var(--display);white-space:nowrap}}
.subhead{{color:var(--ink)}} .body{{color:var(--ink)}} .muted{{color:var(--ink-muted)}}
.caption{{color:var(--ink-muted)}} .disclaimer{{color:var(--ink-muted)}}
.label{{color:var(--ink)}}
mark{{background:linear-gradient(transparent 74%,color-mix(in srgb,var(--accent) 78%,transparent) 74%,
 color-mix(in srgb,var(--accent) 78%,transparent) 94%,transparent 94%);color:inherit;padding:0 0.04em}}
.grp{{display:flex;flex-direction:column}}
.cellrow .cellnum{{font-size:{_px(44 * u)};min-width:{_px(92 * u)}}}
.kick{{display:flex;align-items:center;gap:{_px(16 * u)}}}
.kbar{{display:inline-block;width:{_px(46 * u)};height:{_px(6 * u)};background:var(--accent);border-radius:{_px(3 * u)}}}
.points{{display:flex;flex-direction:column;gap:{_px(16 * u)}}}
.point{{display:flex;gap:{_px(18 * u)};align-items:baseline}}
.pnum{{color:var(--primary);min-width:{_px(44 * u)};font-variant-numeric:tabular-nums;font-size:0.72em;font-weight:700}}
.footer{{position:absolute;display:flex;flex-direction:column;justify-content:flex-end;gap:{_px(8 * u)};overflow:hidden}}
.footer .rule{{height:{_px(2 * u)};background:var(--rule);width:100%}}
.footrow{{display:flex;align-items:flex-end;justify-content:space-between;gap:{_px(24 * u)}}}
.footside{{display:flex;align-items:center;flex:0 0 auto}}
.badge{{font-size:{_px(17 * u)};font-weight:600;letter-spacing:0.04em;color:var(--ink-muted);
 border:{_px(1.5 * u)} solid var(--rule);border-radius:{_px(40 * u)};padding:{_px(5 * u)} {_px(12 * u)};white-space:nowrap}}
.counter{{color:var(--ink-muted);font-variant-numeric:tabular-nums;white-space:nowrap}}
.figwrap{{display:flex;flex-direction:column;gap:{_px(6 * u)}}}
.accentrule{{width:{_px(120 * u)};height:{_px(10 * u)};background:var(--accent);border-radius:{_px(5 * u)}}}
.cell,.side,.myth,.fact{{position:absolute;background:var(--surface);border-radius:{_px(radius)};
 border:{_px(1.5 * u)} solid var(--rule)}}
.cellin{{position:absolute;inset:{_px(30 * u)};display:flex;flex-direction:column;gap:{_px(12 * u)};overflow:hidden}}
.cellnum{{color:var(--primary);font-size:{_px(30 * u)};flex:0 0 auto}}
.cellrow .cellin{{inset:{_px(12 * u)} {_px(28 * u)}}}
.sinkc{{color:var(--surface-ink)}} .sinkh{{color:var(--surface-ink)}}
.cell .subhead,.side .label,.fact .label,.myth .label,.side .sidefig{{color:var(--surface-ink)}}
.sideB{{border-color:var(--accent);border-width:{_px(3 * u)}}}
.sbarwrap{{flex:1 1 auto;min-height:{_px(40 * u)};display:flex;align-items:flex-end;justify-content:flex-start;
 width:42%}} .sbarwrap.h{{flex:0 0 {_px(30 * u)};width:100%;align-items:stretch}}
.sbar{{background:var(--data-1);border-radius:{_px(10 * u)}}} .sbarB{{background:var(--data-2)}}
.sidept{{padding-left:{_px(14 * u)};border-left:{_px(3 * u)} solid var(--rule)}}
.vs{{position:absolute;border-radius:50%;background:var(--accent);display:flex;align-items:center;
 justify-content:center}} .vs .label{{color:var(--on-accent);font-size:{_px(28 * u)}}}
.myth{{opacity:1}} .myth .subhead{{color:var(--surface-ink);opacity:0.9}}
.struck{{text-decoration:line-through;text-decoration-thickness:{_px(3 * u)};text-decoration-color:var(--accent)}}
.fact{{border-left:{_px(10 * u)} solid var(--accent)}}
.clist{{display:flex;flex-direction:column;gap:{_px(26 * u)}}}
.crow{{display:flex;gap:{_px(20 * u)};align-items:center}}
.cmark{{flex:0 0 auto;display:inline-flex}}
.track{{position:absolute;background:var(--rule);border-radius:{_px(3 * u)}}}
.node{{position:absolute;border-radius:50%;background:var(--bg);border:{_px(5 * u)} solid var(--primary)}}
.nodeEnd{{background:var(--accent);border-color:var(--accent)}}
.ms{{position:absolute;display:flex;flex-direction:column;align-items:center;text-align:center;gap:{_px(4 * u)};
 overflow:hidden}}
.ms.row{{flex-direction:row;align-items:center;justify-content:flex-start;gap:{_px(24 * u)};text-align:left}}
.msval{{color:var(--display);font-variant-numeric:tabular-nums;white-space:nowrap}}
.pcard{{background:var(--surface);border-radius:{_px(radius)};border:{_px(1.5 * u)} solid var(--rule);
 border-left:{_px(10 * u)} solid var(--accent);padding:{_px(26 * u)} {_px(30 * u)}}}
.pgrid{{display:grid;grid-template-columns:1fr 1fr;gap:{_px(16 * u)}}}
.pchip{{background:var(--surface);border-radius:{_px(radius * 0.7)};border:{_px(1.5 * u)} solid var(--rule);
 padding:{_px(18 * u)} {_px(22 * u)};display:flex;flex-direction:column;gap:{_px(6 * u)}}}
.pchipB{{border-color:var(--accent);border-width:{_px(3 * u)}}} .pchip .msval{{color:var(--surface-ink)}}
.pslot{{position:absolute;border-radius:{_px(8 * u)};background:var(--surface);border:{_px(4 * u)} solid var(--accent)}}
.lt{{position:absolute;display:flex;align-items:stretch;gap:{_px(16 * u)};background:var(--surface);
 border-radius:{_px(18 * u)};padding:{_px(18 * u)} {_px(26 * u)}}}
.ltbar{{width:{_px(8 * u)};background:var(--accent);border-radius:{_px(4 * u)}}}
.ltin{{display:flex;flex-direction:column;gap:{_px(4 * u)}}} .lt .subhead,.lt .caption{{color:var(--surface-ink)}}
{_type_css(s)}
"""
    return ("<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; img-src data:; "
            f"font-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'\">"
            f"<style>{css}</style></head><body>"
            f'<div class="bg" data-layer="background" data-el="background"></div>{body}'
            f"<script>{_JS}</script></body></html>")


__all__ = ["Cell", "PageSpec", "Side", "overlay_opacity", "page_html"]
