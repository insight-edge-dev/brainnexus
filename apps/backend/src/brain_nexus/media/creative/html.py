"""Layered HTML pages (the families are in ``layouts``) (Mission 41 Lane C, operator-approved beyond RC4; sandbox, pre-T00).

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
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from brain_nexus.media.creative.design import TypeScale
from brain_nexus.media.creative import language as lang
from brain_nexus.media.creative.fonts import FontSet, font_stack
from brain_nexus.media.creative.palette import Palette, contrast, mix
from brain_nexus.media.subtitles import UNITS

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
    chart_draw: Callable[[int, int], str] | None = None  # the same verified chart at the size of its box
    artwork_svg: str = ""
    scene: str | None = None  # concept illustration (``illustration.SCENES``); None: provider image or stand-in
    cell_scenes: list[str | None] = field(default_factory=list)
    side_scenes: list[str | None] = field(default_factory=list)
    milestone_ratio: list[float] = field(default_factory=list)  # each value / the largest one, from the calculation
    flip: bool = False  # mirrored arrangement
    artwork_tones: tuple[str, ...] = ()  # provider image: its measured colours (default: the palette's artwork tones)
    disclaimer: str = ""
    source_line: str = ""
    counter: str = ""
    badge: str = "Synthetic sandbox render"
    badge_px: float = 17.0  # at the 1080 reference; larger where a voice or presenter has to be disclosed
    brand_name: str = ""
    logos: tuple[Any, ...] = ()  # ``logo.Mark``: the approved versions of the brand's logo; they stand in place of the written name
    video: bool = False
    presenter: dict[str, int] | None = None  # {x,y,w,h}: a reserved window (video presenter scenes)
    framing: str = ""  # how that window stands in a tall frame: "lead", "aside" or "card"
    lower_third: tuple[str, str] | None = None
    max_lines: dict[str, int] = field(default_factory=dict)
    thumb: bool = False  # thumbnail: one big message, display sizes boosted
    language: str = "en"
    image: Any = None  # ``provider_media.Artwork``: the picture is the main visual (``photo``)
    variant: int = 0  # 0: the picture as it is; more: another view of a picture the piece already showed
    placed: list[dict[str, Any]] = field(default_factory=list)  # filled by the page: where the picture stands, its crop
    presenter_full: bool = False  # the presenter's clip fills the (tall) frame under the words
    top_safe: float = 0.0  # the platform's own safe top, where the AI line of a full-frame presenter stands
    headline_spoken: bool = False  # the speech begins with the headline: the captions already show it
    presenter_framed: bool = False  # a wide clip fills the top of a tall frame, the words stand under it
    cut: bool = False  # the unit's picture takes over from the presenter for a while: the longer words belong there
    shot: Any = None  # ``direct.Shot``: one shot of a video, drawn by ``shots`` instead of a layout family
    area: Any = None  # ``shots.Area``
    under_tones: tuple[str, ...] = ()  # measured colours of a clip where words stand on it
    face_low: float = 0.0  # share of the frame's height where the presenter's chin is; 0: not measured
    words_up: bool = False  # on a B-roll clip: the words stand in the upper part
    whole: bool = True  # of a motion-graphics clip: it fills the frame; False: it stands on the brand colour
    quiet_note: str = ""  # a source that is named in the line of fine print
    type_k: float = 1.0  # a repair sets display type this much smaller
    words_off: bool = False  # a repair took the words off the picture: they get the brand's colour beside or after it
    cards: bool = False  # a static page around a real picture (``cards``)
    borrowed: bool = False  # the picture belongs to another page of the piece: this page is one of type
    deep: bool = False  # the words stand on the brand's deep colour (covers, closing lines)
    half: bool = False  # the picture takes one half of the page, the words the other
    saves: bool = False  # the last page of a carousel: its line says what to do next
    backdrop: bool = False  # set by the page: a picture runs down to the lower edge of the frame
    environ: Any = None  # ``(w, h, dark, tone) -> markup``: the category's own drawn environment behind the words (directed pieces)
    still: Any = None  # ``stills``: how a directed still page was composed
    thing: str = ""  # the drawn object of the scene (``objects``), in a film that has no photograph
    near: bool = False  # the object stands closer and is cut by the frame
    sense: str = ""  # what the scene says, for the place it stands in (``stills.SENSES``)
    mood: str = ""  # "dark" or "light": every drawn page of the piece plays in this light; "": the page's own tone decides
    brand_card: bool = False  # the closing page of a video: the brand signs it
    share: float = 0.0  # of a tall frame that a framed presenter fills; 0: the usual share


# ---- page API ---------------------------------------------------------------------------------------------------
_JS = r"""
(function(){
const cnv=document.createElement('canvas').getContext('2d');
function lh(n){const cs=getComputedStyle(n);const v=parseFloat(cs.lineHeight);return isNaN(v)?parseFloat(cs.fontSize)*1.2:v;}
function lines(n){const r=n.getBoundingClientRect();return Math.max(1,Math.round(r.height/lh(n)));}
function fallback(text,weight){const out=new Set();for(const ch of new Set(Array.from(text))){if(/\s/.test(ch))continue;
 cnv.font=weight+" 48px 'BN Sans', monospace";const a=cnv.measureText(ch).width;
 cnv.font=weight+" 48px 'BN Sans', serif";const b=cnv.measureText(ch).width;if(Math.abs(a-b)>0.01)out.add(ch);}return Array.from(out);}
function broken(el){const w=document.createTreeWalker(el,NodeFilter.SHOW_TEXT|NodeFilter.SHOW_ELEMENT),rows=[[]];let home=null;
 while(w.nextNode()){const n=w.currentNode;if(n.nodeType===1){if(n.tagName==='BR')rows.push([]);continue;}
  let a=n.parentElement;while(a!==el&&getComputedStyle(a).display==='inline')a=a.parentElement;if(a!==home){rows.push([]);home=a;}rows[rows.length-1].push(n);}
 return rows.flatMap(ns=>torn(ns,el));}  // a line set on its own ends its last word
function torn(ns,el){const at=p=>{for(const n of ns){if(p<n.length)return [n,p];p-=n.length;}return null;},g=document.createRange(),out=[];
 for(const m of ns.map(n=>n.data).join('').matchAll(/[^\s\u2013\u2014/-]{2,}/g)){const a=at(m.index),b=at(m.index+m[0].length-1);g.setStart(a[0],a[1]);g.setEnd(b[0],b[1]+1);
  const t=Array.from(g.getClientRects()).filter(r=>r.width>1).map(r=>r.top+r.height/2);if(t.length>1&&Math.max(...t)-Math.min(...t)>lh(el)*0.5)out.push(m[0]);}return out;}
function ink(n){const g=document.createRange();g.selectNodeContents(n);const q=Array.from(g.getClientRects()).filter(r=>r.width>0&&r.height>0);
 if(!q.length)return null;const x=Math.min(...q.map(r=>r.left)),y=Math.min(...q.map(r=>r.top));
 return {x:x,y:y,w:Math.max(...q.map(r=>r.right))-x,h:Math.max(...q.map(r=>r.bottom))-y};}
function struck(n){return [n,...n.querySelectorAll('*')].some(e=>getComputedStyle(e).textDecorationLine.includes('line-through'));}
function extent(box){const b=box.getBoundingClientRect();let top=b.top,bot=b.top,right=b.left;
 for(const c of box.children){const r=c.getBoundingClientRect();if(r.width===0&&r.height===0)continue;top=Math.min(top,r.top);bot=Math.max(bot,r.bottom);right=Math.max(right,r.right);}
 return {over:(top<b.top-1)||(bot>b.bottom+1)||(right>b.right+1)};}
function fit(){for(const box of document.querySelectorAll('[data-fit-box]')){const items=Array.from(box.querySelectorAll('[data-fit]'));
 const base=items.map(n=>parseFloat(getComputedStyle(n).fontSize));let s=1.0,ok=false;
 for(let k=0;k<12;k++){items.forEach((n,i)=>{n.style.fontSize=(base[i]*s)+'px';});
  const linesOk=items.every(n=>lines(n)<=parseInt(n.dataset.maxLines||'99'));
  const fits=!extent(box).over&&box.scrollWidth<=box.clientWidth+1&&items.every(n=>n.scrollWidth<=n.clientWidth+1);
  if(linesOk&&fits){ok=true;break;} if(s*0.94<0.6)break; s*=0.94;}
 items.forEach(n=>{n.dataset.fitScale=s.toFixed(3);n.dataset.fitOk=ok?'1':'0';});box.dataset.fitScale=s.toFixed(3);box.dataset.fitOk=ok?'1':'0';box.__b=base;}
 // equal parts of one design (rows, cells, sides) share the smallest size any of them needed
 const gs={};document.querySelectorAll('[data-fit-group]').forEach(b=>{(gs[b.dataset.fitGroup]=gs[b.dataset.fitGroup]||[]).push(b);});
 for(const g of Object.values(gs)){const m=Math.min(...g.map(b=>parseFloat(b.dataset.fitScale)));g.forEach(b=>{b.dataset.fitScale=m.toFixed(3);
  Array.from(b.querySelectorAll('[data-fit]')).forEach((n,i)=>{n.style.fontSize=(b.__b[i]*m)+'px';n.dataset.fitScale=m.toFixed(3);});});}}
// words that are read together stay on one line: a figure and its unit, a Hindi word and the particle after it. Only where
// that costs neither a line nor size.
const UNITS=new Set(@UNITS@),PARTICLE=/^(में|का|की|के|को|से|पर|है|हैं|तक|ने|भी|ही|था|थे|थी)[.,;:?!।]*$/;
function hold(){for(const el of document.querySelectorAll('[data-text="1"]')){if(lines(el)<2)continue;
 const w=document.createTreeWalker(el,NodeFilter.SHOW_TEXT),ns=[];while(w.nextNode())ns.push(w.currentNode);
 const all=ns.map(n=>n.data).join('');const at=p=>{for(const n of ns){if(p<n.length)return [n,p];p-=n.length;}return null;};
 const put=(p,c)=>{const [n,i]=at(p);n.data=n.data.slice(0,i)+c+n.data.slice(i+1);};
 for(const m of all.matchAll(/(\S+) (?=(\S+))/g)){const next=m[2].replace(/[.,;:?!।"')]+$/,'').toLowerCase();
  if(!(/^[^\w\s]*\d[\d,.]*%?$/.test(m[1])&&UNITS.has(next))&&!PARTICLE.test(m[2]))continue;
  const p=m.index+m[1].length,was=lines(el),wide=el.scrollWidth;put(p,'\u00a0');
  const g=document.createRange(),a=at(m.index),b=at(p+m[2].length);g.setStart(a[0],a[1]);g.setEnd(b[0],b[1]+1);
  const tops=Array.from(g.getClientRects()).filter(r=>r.width>1).map(r=>r.top+r.height/2);
  if(lines(el)>was||el.scrollWidth>Math.max(wide,el.clientWidth+1)||Math.max(...tops)-Math.min(...tops)>lh(el)*0.5)put(p,' ');}}}
function progress(p){const q=Math.max(0,Math.min(1,p));document.documentElement.style.setProperty('--p',q);
 document.querySelectorAll('[data-anim="reveal"]').forEach(n=>{n.setAttribute('width',String(parseFloat(n.dataset.full)*q));});
 document.querySelectorAll('[data-anim="grow"]').forEach(n=>{const w=parseFloat(n.dataset.full)*Math.min(1,q/0.92);
  n.setAttribute('width',String(w));if(n.dataset.neg==='1')n.setAttribute('x',String(parseFloat(n.dataset.zero)-w));});
 document.querySelectorAll('[data-anim="bar"]').forEach(n=>{const f=parseFloat(n.dataset.full),b=parseFloat(n.dataset.base);
  const t=Math.max(0,Math.min(1,(q-parseFloat(n.dataset.delay||'0'))/Math.max(0.05,1-parseFloat(n.dataset.delay||'0'))));
  const e=1-Math.pow(1-t,3);n.setAttribute('height',String(f*e));n.setAttribute('y',String(b-f*e));});
 document.querySelectorAll('[data-anim="rise"]').forEach(n=>{const a=parseFloat(n.dataset.at||'0')*0.7;
  const t=Math.max(0,Math.min(1,(q-a)/0.3));if(t>=1){n.style.transform='';n.style.opacity='';return;}
  const e=1-Math.pow(1-t,3);n.style.opacity=String(Math.min(1,t*2.5));n.style.transform='translateY('+((1-e)*46)+'px) scale('+(0.72+0.28*e)+')';});
 document.querySelectorAll('[data-anim="appear"]').forEach(n=>{n.style.opacity=(q>=parseFloat(n.dataset.at||'1')-1e-6)?'1':'0';});
 // from data-at to data-end (shares of the whole build-up): fade, up, draw (a path draws itself), count (a number runs up)
 document.querySelectorAll('[data-anim="fade"],[data-anim="up"],[data-anim="draw"],[data-anim="count"],[data-anim="slide"]').forEach(n=>{
  const a=parseFloat(n.dataset.at||'0'),z=parseFloat(n.dataset.end||String(Math.min(1,a+0.18)));
  const t=Math.max(0,Math.min(1,(q-a)/Math.max(0.001,z-a))),e=n.dataset.even?t:1-Math.pow(1-t,3),k=n.dataset.anim;
  if(k==='fade'){n.style.opacity=String(e);}
  else if(k==='up'){n.style.opacity=String(Math.min(1,t*2));n.style.transform=t>=1?'':'translateY('+((1-e)*parseFloat(n.dataset.by||'40'))+'px)';}
  else if(k==='slide'){n.style.transform=t>=1?'':'translate('+((1-e)*parseFloat(n.dataset.dx||'0'))+'px,'+((1-e)*parseFloat(n.dataset.dy||'0'))+'px)';}
  else if(k==='draw'){n.setAttribute('pathLength','1');n.style.strokeDasharray=t>=1?'':'1 1';n.style.strokeDashoffset=t>=1?'':String(1-e);n.style.opacity=t<=0?'0':'';}
  else{const f=parseFloat(n.dataset.from||'0'),to=parseFloat(n.dataset.to),d=parseInt(n.dataset.digits||'0');if(!n.dataset.final)n.dataset.final=n.textContent;
   n.textContent=t>=1?n.dataset.final:(n.dataset.pre||'')+(f+(to-f)*e).toLocaleString(n.dataset.locale||'en-US',{minimumFractionDigits:d,maximumFractionDigits:d})+(n.dataset.post||'');}});}
window.__bn={
 async prepare(){const all=document.body.innerText;for(const w of [300,400,500,600,700,800,900]){try{await document.fonts.load(w+" 48px 'BN Sans'",all);}catch(e){}}
  await document.fonts.ready;fit();hold();progress(1);},
 metrics(){const out=[];document.querySelectorAll('[data-el]').forEach(n=>{const r=n.getBoundingClientRect();const cs=getComputedStyle(n);
  const t=n.dataset.text==='1'?n.innerText.replace(/\u00a0/g,' '):'';out.push({id:n.dataset.el,layer:n.dataset.layer||null,role:n.dataset.role||null,
  box:{x:r.x,y:r.y,w:r.width,h:r.height},font_px:parseFloat(cs.fontSize),weight:cs.fontWeight,lines:t?lines(n):0,
  max_lines:parseInt(n.dataset.maxLines||'0'),overflow:t?(n.scrollWidth>n.clientWidth+1):false,
  fit_scale:parseFloat(n.dataset.fitScale||'1'),fit_ok:n.dataset.fitOk!=='0',chars:t.length,text:t.slice(0,600),
  fallback:t?fallback(t,cs.fontWeight):[],color:cs.color,ink:t?ink(n):null,struck:t?struck(n):false});});
  const st=Array.from(document.querySelectorAll('svg text')).map(n=>n.textContent).join(' ');
  out.push({id:'svg_text',layer:'chart',role:'svg_text',box:null,font_px:0,weight:'400',lines:0,max_lines:0,overflow:false,fit_scale:1,fit_ok:true,chars:st.length,text:st.slice(0,600),fallback:st?fallback(st,'400'):[],color:''});
  const boxes=Array.from(document.querySelectorAll('[data-fit-box]')).map(b=>({id:b.dataset.fitBox,fit_ok:b.dataset.fitOk!=='0',scale:parseFloat(b.dataset.fitScale||'1')}));
  const tn=Array.from(document.querySelectorAll('[data-text="1"]')).filter(n=>n.innerText.trim().length>0);const coll=[];
  for(let i=0;i<tn.length;i++)for(let j=i+1;j<tn.length;j++){const a=tn[i],b=tn[j];if(a.contains(b)||b.contains(a))continue;
   const v=a.closest('[data-alt]'),w=b.closest('[data-alt]');if(v&&w&&v!==w)continue;  // never on screen together
   const p=a.getBoundingClientRect(),q=b.getBoundingClientRect();const ox=Math.min(p.right,q.right)-Math.max(p.left,q.left);
   const oy=Math.min(p.bottom,q.bottom)-Math.max(p.top,q.top);if(ox>4&&oy>4)coll.push({a:a.dataset.el,b:b.dataset.el,w:ox,h:oy});}
  const ct=Array.from(document.querySelectorAll('[data-layer="chart"] svg text')).map(n=>({t:n.textContent,r:n.getBoundingClientRect()}));const cc=[];
  for(let i=0;i<ct.length;i++)for(let j=i+1;j<ct.length;j++){const p=ct[i].r,q=ct[j].r,h=Math.min(p.height,q.height);
   if(Math.min(p.right,q.right)-Math.max(p.left,q.left)>2&&Math.min(p.bottom,q.bottom)-Math.max(p.top,q.top)>h*0.3)cc.push([ct[i].t,ct[j].t]);}
  document.querySelectorAll('[data-layer="chart"] svg').forEach(v=>{const b=v.getBoundingClientRect();v.querySelectorAll('text').forEach(n=>{const r=n.getBoundingClientRect();
   if(r.width&&(r.right>b.right+3||r.left<b.left-3||r.bottom>b.bottom+3||r.top<b.top-3))cc.push([n.textContent,'the edge of the chart']);});});
  // the same while the diagram builds up: names that cross each other on their way, words outside the block they stand in
  const mv=[],dg=document.querySelectorAll('[data-layer="chart"] svg[data-diagram]');
  if(dg.length){const seen=new Set();const shown=n=>{let o=1,a=n;while(a&&a.tagName!=='svg'){o*=parseFloat(getComputedStyle(a).opacity);a=a.parentElement;}return o;};
   const all=Array.from(dg).flatMap(v=>Array.from(v.querySelectorAll('text')));
   for(let k=0;k<=24;k++){progress(k/24);const vs=all.filter(n=>shown(n)>0.3).map(n=>({n:n,r:n.getBoundingClientRect()})).filter(x=>x.r.width>1&&x.r.height>1);
    for(let i=0;i<vs.length;i++){const p=vs[i].r;
     const home=vs[i].n.dataset.in;if(home){const b=vs[i].n.ownerSVGElement.querySelector('[data-block="'+home+'"]').getBoundingClientRect();
      if(p.left<b.left-3||p.right>b.right+3||p.top<b.top-3||p.bottom>b.bottom+3){const key='b'+all.indexOf(vs[i].n);if(!seen.has(key)){seen.add(key);mv.push([vs[i].n.textContent,'outside its block',k/24]);}}}
     for(let j=i+1;j<vs.length;j++){const q=vs[j].r,h=Math.min(p.height,q.height);
      if(Math.min(p.right,q.right)-Math.max(p.left,q.left)>3&&Math.min(p.bottom,q.bottom)-Math.max(p.top,q.top)>h*0.34){const key=all.indexOf(vs[i].n)+'-'+all.indexOf(vs[j].n);
       if(!seen.has(key)){seen.add(key);mv.push([vs[i].n.textContent,vs[j].n.textContent,k/24]);}}}}}
   progress(1);}
  const clipped=tn.filter(n=>{const r=n.getBoundingClientRect();let a=n.parentElement;
   while(a&&a!==document.body){const cs=getComputedStyle(a);if(cs.overflow!=='visible'||cs.overflowY!=='visible'){const q=a.getBoundingClientRect();
    return r.bottom>q.bottom+1||r.top<q.top-1||r.right>q.right+1||r.left<q.left-1;}a=a.parentElement;}return false;}).map(n=>n.dataset.el);
  const torn=tn.flatMap(n=>broken(n));
  const outside=tn.filter(n=>{const r=n.getBoundingClientRect();return r.left<-1||r.top<-1||r.right>innerWidth+1||r.bottom>innerHeight+1;}).map(n=>n.dataset.el);
  const art=Array.from(document.querySelectorAll('[data-layer="artwork"]')).map(n=>{const r=n.getBoundingClientRect();return {id:n.dataset.el,box:{x:r.x,y:r.y,w:r.width,h:r.height},opacity:parseFloat(getComputedStyle(n).opacity)};});
  const pics=[];document.querySelectorAll('[data-layer="artwork"] svg[data-scene]').forEach(v=>{const f=v.closest('[data-layer]').getBoundingClientRect();
   v.querySelectorAll('[data-anim="rise"]').forEach((n,i)=>{if(i===0)return;const r=(n.closest('[clip-path]')?v.querySelector('[data-anim="rise"]'):n).getBoundingClientRect();const x=Math.max(r.x,f.x),y=Math.max(r.y,f.y);
    pics.push({scene:v.dataset.scene,x:x,y:y,w:Math.min(r.right,f.right)-x,h:Math.min(r.bottom,f.bottom)-y});});});
  const charts=Array.from(document.querySelectorAll('[data-layer="chart"] svg')).map(v=>{const r=v.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height};}).filter(r=>r.w&&r.h);
  return {elements:out,charts:charts,pictures:pics,fit_boxes:boxes,collisions:coll,chart_collisions:cc,moving_collisions:mv,outside:outside,clipped:clipped,torn:torn,artwork:art,viewport:{w:innerWidth,h:innerHeight},fonts_ready:document.fonts.status};},
 show(shot){const root=document.documentElement;root.classList.toggle('transparent',!!shot.transparent);
  const nodes=Array.from(document.querySelectorAll('[data-layer]'));
  if(shot.element){const t=document.querySelector('[data-el="'+shot.element+'"]');nodes.forEach(n=>{n.style.visibility='hidden';});
   if(!t)return {box:null};t.style.visibility='visible';t.querySelectorAll('[data-layer]').forEach(n=>{n.style.visibility='visible';});
   progress(shot.progress==null?1:shot.progress);const r=t.getBoundingClientRect();const pad=Math.ceil(Math.max(6,r.height*0.06));
   return {box:{x:r.x-pad,y:r.y-pad,w:r.width+2*pad,h:r.height+2*pad}};}
  nodes.forEach(n=>{n.style.visibility=(!shot.layers||shot.layers.includes(n.dataset.layer))?'visible':'hidden';});
  if(shot.step!=null)nodes.forEach(n=>{const h=n.closest('[data-step]');if((h?parseInt(h.dataset.step):0)!==shot.step)n.style.visibility='hidden';});
  if(shot.hide)document.querySelectorAll('[data-el="'+shot.hide+'"]').forEach(n=>{n.style.visibility='hidden';});
  progress(shot.progress==null?1:shot.progress);
  if(shot.clip_element){const t=document.querySelector('[data-el="'+shot.clip_element+'"]');if(!t)return {box:null};
   const r=t.getBoundingClientRect();return {box:{x:r.x,y:r.y,w:r.width,h:r.height}};}
  return {box:null};}
};})();
"""
_SCRIPT = _JS.replace("@UNITS@", json.dumps(sorted(UNITS)))


# ---- helpers ----------------------------------------------------------------------------------------------------
NOTICE_MIN_PX = 28.0  # smallest required notice in a frame 1080 px wide; it grows with the frame's width
FINE_VIDEO_PX = 30.0  # fine print at the 1080 reference: 10 px on a phone that shows the frame 360 px wide
NOTICE_WIDE_PX = 50.0  # the same notice in a 1920 px wide frame, which a phone shows no wider
SMALL_VIDEO_PX = 30.0  # any other word of a video: 10 px there
FINE_COVER_PX, SMALL_COVER_PX = 41.0, 42.0  # a wide cover shown over a phone's full width is much smaller: 7.7 px there


def _u(s: PageSpec) -> float:
    return min(s.width, s.height) / 1080.0


def _aspect(s: PageSpec) -> str:
    r = s.width / s.height
    return "9:16" if r < 0.7 else "4:5" if r < 0.9 else "1:1" if r < 1.2 else "16:9"


def _px(v: float) -> str:
    return f"{round(v, 1)}px"


def _phone(s: PageSpec) -> bool:
    """A frame seen on a phone over its full width: a video, or the cover of one."""
    return s.video or (s.thumb and _aspect(s) in ("9:16", "16:9"))


def _fine(s: PageSpec) -> float:
    """Size of the fine print of a video or its cover at the 1080 reference."""
    return FINE_COVER_PX if s.thumb and _aspect(s) == "16:9" else FINE_VIDEO_PX


def notice_px(s: PageSpec) -> float:
    """Size of the required notice at the 1080 reference."""
    return NOTICE_WIDE_PX if _aspect(s) == "16:9" else FINE_VIDEO_PX * (1.1 if s.language == "hi" else 1.0)


def _size(s: PageSpec, lv: Any) -> float:
    k = {"9:16": 1.12, "4:5": 1.04, "1:1": 1.0, "16:9": 0.96}[_aspect(s)] if lv.role in (
        "display", "headline", "figure") else 1.0
    if s.thumb and lv.role in ("display", "headline", "figure"):
        k *= 1.5  # read at thumbnail size in a feed
    if s.video and lv.role in ("body", "caption"):
        k *= 1.12 if _aspect(s) != "9:16" else 1.22  # video text is read at speed: bigger supporting copy
    elif lv.role == "caption":
        k *= 1.14  # support copy on cards
    size = lv.size_px * k
    if _phone(s):  # a phone shows the short side at about 360 px
        small = SMALL_COVER_PX if s.thumb and _aspect(s) == "16:9" else SMALL_VIDEO_PX
        size = max(size, _fine(s) if lv.role == "disclaimer" else small)
    return size * _u(s)


def _lh(s: PageSpec, lv: Any) -> float:
    """Line height of a type level; Devanagari has signs above and below its letters and needs more."""
    if s.language != "hi":
        return float(lv.line_height)
    return max(float(lv.line_height), 1.3 if lv.role in ("display", "headline", "figure") else 1.48)


def _vis(text: str) -> int:
    return lang.visible_len(text)


def _line_px(s: PageSpec, role: str) -> float:
    """Line height in px of a type role at this frame (layout boxes sized to the copy they hold)."""
    lv = next(x for x in s.scale.levels if x.role == role)
    return _size(s, lv) * _lh(s, lv)


def _type_css(s: PageSpec) -> str:
    out = []
    for lv in s.scale.levels:
        size = _size(s, lv)
        num = "font-variant-numeric:tabular-nums lining-nums;" if lv.numerals == "tabular" else ""
        case = "text-transform:uppercase;" if lv.case == "upper" else ""
        track = lv.tracking_em if s.language != "hi" else 0  # spacing would tear the headline stroke of Devanagari
        out.append(f".{lv.role}{{font-size:{_px(size)};font-weight:{lv.weight};line-height:{_lh(s, lv)};"
                   f"letter-spacing:{track}em;{num}{case}}}")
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


def whole_words(text: str) -> str:
    """Escaped text in which "stop-loss" is never broken at its hyphen."""
    return re.sub(r"[^\s<>&;]+-[^\s<>&;]+", lambda m: f'<span style="white-space:nowrap">{m[0]}</span>', E(text))


def _headline_html(text: str, highlight: str) -> str:
    if highlight and highlight in text:
        a, b = text.split(highlight, 1)
        if a[-1:].isalnum() or a[-1:] == "-" or b[:1].isalnum() or b[:1] == "-":  # a part of a word: left as it is
            return f"{E(a)}<mark>{E(highlight)}</mark>{E(b)}"
        return f"{whole_words(a)}<mark>{whole_words(highlight)}</mark>{whole_words(b)}"
    return whole_words(text)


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
    svg = s.chart_draw(round(w), round(h)) if s.chart_draw is not None else s.chart_svg  # drawn for its own box
    return f'<div class="chart" data-layer="chart" data-el="chart" style="{_box(x, y, w, h)}">{svg}</div>'


def _footer(s: PageSpec, x: float, y: float, w: float, h: float) -> str:
    u = _u(s)
    side = []
    if s.counter:
        side.append(f'<div class="label counter" data-layer="furniture" data-el="counter" data-text="1">'
                    f'{E(s.counter)}</div>')
    if s.badge:
        side.append(f'<div class="badge" data-layer="furniture" data-el="badge" data-text="1"'
                    f'{"" if s.badge_px == 17 else f' style="font-size:{_px(s.badge_px * u)}"'}>{E(s.badge)}</div>')
    fine = f' style="font-size:{_px(_fine(s) * u)};line-height:1.3"' if _phone(s) else ""
    src = (f'<div class="caption source" data-layer="furniture" data-el="source" data-text="1" data-fit '
           f'data-max-lines="{3 if _phone(s) else 2}"{fine}>{E(s.source_line)}</div>') if s.source_line else ""
    dis = _t("disclaimer", "disclaimer", s.disclaimer, max_lines=3, style="flex:1 1 auto;min-width:0" + (";line-height:1.3" if _phone(s) else "")) if s.disclaimer else ""
    row = f'<div class="footside" style="gap:{_px(14 * u)}">{"".join(side)}</div>'
    if _phone(s):  # large enough for a phone: the lines stand one above the other, each over the full width
        body = f'{row if side else ""}{src}{dis}'
    else:
        body = f'{src}<div class="footrow">{dis}{row}</div>'
    return (f'<div class="footer" data-fit-box="footer" style="{_box(x, y, w, h)}">'
            f'<div class="rule" data-layer="surface" data-el="footer_rule"></div>{body}</div>')


TIGHT = ' style="line-height:1.15"'  # one line: its box needs no room for signs of a next line


def _kicker(s: PageSpec, el: str = "kicker") -> str:
    if not s.kicker:
        return ""
    # the measured element carries the label size itself (a bare div would report the browser default 16 px)
    return (f'<div class="kick label" data-layer="typography" data-el="{el}" data-role="label" data-text="1">'
            f'<span class="kbar" data-layer="surface" data-el="{el}_bar"></span>'
            f'<span class="label"{TIGHT if s.language == "hi" else ""}>{E(s.kicker)}</span></div>')


def _points(s: PageSpec, items: list[str], el: str, *, numbered: bool = True, max_lines: int = 3) -> str:
    out = []
    for i, p in enumerate(items):
        num = (f'<span class="pnum label" data-layer="typography" data-el="{el}_n{i + 1}">{i + 1:02d}</span>'
               if numbered else '<span class="pdot" data-layer="surface"></span>')
        out.append(f'<div class="point body" data-step="{i + 1}" data-layer="typography" data-el="{el}_{i + 1}" data-text="1" data-fit '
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
    if _phone(s):
        fh = _foot_height(s, {}, (x1 - x0) * (0.5 if _aspect(s) == "16:9" else 1.0))
    return {"x0": x0, "y0": y0, "x1": x1, "y1": y1, "w": x1 - x0, "h": y1 - y0, "fh": fh, "gap": 36 * u,
            "cy1": y1 - fh - 28 * u}


def _foot(s: PageSpec, z: dict[str, float], x: float, w: float) -> str:
    """Footer anchored to the safe bottom; as tall as its fine print needs at this width."""
    fh = _foot_height(s, z, w)
    return _footer(s, x, z["y1"] - fh, w, fh)


def _foot_top(s: PageSpec, z: dict[str, float], w: float) -> float:
    return z["y1"] - _foot_height(s, z, w) - 28 * _u(s)


def _foot_height(s: PageSpec, z: dict[str, float], w: float) -> float:
    if _phone(s):
        u, line = _u(s), _fine(s) * _u(s) * 1.3
        rows = sum(min(3, _est_lines(t, _fine(s) * u, w, em=0.53)) * line + 8 * u
                   for t in (s.source_line, s.disclaimer) if t)
        return rows + ((s.badge_px * 1.3 + 21) * u if s.badge or s.counter else 0) + 12 * u
    if w >= s.width * 0.62:
        return z["fh"]
    u, most = _u(s), z["fh"] * 1.5  # a narrow column wraps the fine print more: estimate it, never above the old rule
    cap, dis = s.scale.level("caption"), s.scale.level("disclaimer")
    side = (0 if not s.badge else 250 if s.badge_px == 17 else 30 + _vis(s.badge) * s.badge_px * 0.6) * u + (90 if s.counter else 0) * u + (24 * u if s.badge or s.counter else 0)
    src = min(_est_lines(s.source_line, _size(s, cap), w, em=0.56), 2) * _line_px(s, "caption") + 14 * u if s.source_line else 0
    row = min(_est_lines(s.disclaimer, _size(s, dis), max(w - side, w * 0.4), em=0.58), 3) * _line_px(s, "disclaimer")
    return min(most, max(z["fh"] * 0.8, (src + max(row, 44 * u) + 30 * u) * 1.08))


def _est_lines(text: str, font_px: float, width: float, em: float = 0.56) -> int:
    """Estimated wrapped line count of ``text`` at ``font_px`` in ``width`` (greedy word wrap at a conservative
    average glyph advance). Only sizes a layout box: the page's fit pass still measures the real lines."""
    if not text or font_px <= 0 or width <= 0:
        return 0
    per_line = max(1.0, width / (font_px * em))
    lines, cur = 1, 0.0
    for word in text.split():
        add = _vis(word) + (1 if cur else 0)
        if cur and cur + add > per_line:
            lines, cur = lines + 1, float(_vis(word))
        else:
            cur += add
    return lines


def _poster_need(s: PageSpec, w: float, big: float) -> float:
    """Estimated height of the poster text column at full type size: kicker, headline, accent rule, subhead, gaps."""
    u, gap = _u(s), 30 * _u(s)
    lines = min(_est_lines(s.headline, big, w), s.max_lines.get("headline", 5))
    need = lines * big * _lh(s, s.scale.level("display"))
    need += gap + 10 * u  # accent rule
    if s.kicker:
        need += _line_px(s, "label") + gap
    if s.body:
        sub = s.scale.level("subhead")
        need += gap + min(_est_lines(s.body, _size(s, sub), w, em=0.52), 3) * _line_px(s, "subhead")
    return need * 1.08  # measured lines run a little taller than the estimate


def when(lab: str) -> str:
    """A series point in words: ``Y4`` is "Year 4"."""
    return re.sub(r"^([YM])(\d+)$", lambda m: f"{'Year' if m[1] == 'Y' else 'Month'} {m[2]}", lab)


def _presenter_content(s: PageSpec, z: dict[str, float]) -> str:
    """Below the presenter window: the kicker, the headline and ONE supporting element of the unit (the presenter
    speaks the explanation)."""
    u = _u(s)
    fy = _foot_top(s, z, z["w"])
    head = _t("headline", "display" if s.framing == "lead" else "headline", s.headline,
              max_lines=s.max_lines.get("headline", 5 if s.framing == "aside" else 3), inner=_headline_html(s.headline, s.highlight))
    parts = [_kicker(s), head]
    beside = ""
    if s.framing == "aside" and s.presenter:  # the headline has the place beside the presenter, the content all below
        p = s.presenter
        beside = (f'<div class="col" data-fit-box="text" style="{_box(z["x0"], p["y"], p["x"] - z["x0"] - 32 * u, p["h"])}'
                  f'justify-content:center">{head}</div>')
        parts = [_kicker(s)]
    if s.figure:
        parts.append(f'<div class="figwrap">{_t("figure", "figure", s.figure, max_lines=1)}'
                     f'{_t("figure_label", "body", s.figure_label, max_lines=2)}</div>')
    elif s.myth or s.fact:
        parts.append(f'<div class="pcard" data-layer="surface" data-el="mf_box"><div class="grp" '
                     f'style="gap:{_px(10 * u)}">{_t("myth_label", "label", lang.label(s.language, "myth"), max_lines=1)}'
                     f'{_t("myth", "body", s.myth, cls="sinkc", max_lines=3)}'
                     f'{_t("fact_label", "label", lang.label(s.language, "fact"), max_lines=1, style=f"margin-top:{_px(12 * u)}")}'
                     f'{_t("fact", "subhead", s.fact, cls="sinkh", max_lines=4)}</div></div>')
    elif s.milestones:
        chips = "".join(f'<div class="pchip" data-layer="surface" data-el="ms_{i + 1}">'
                        f'{_t(f"ms{i + 1}_val", "subhead", val, cls="msval", max_lines=1)}'
                        f'{_t(f"ms{i + 1}_lab", "label", when(lab), cls="sinkc", max_lines=1)}</div>'
                        for i, (lab, val) in enumerate(s.milestones[:4]))
        parts.append(f'<div class="pgrid">{chips}</div>')
    elif s.sides:
        chips = "".join(f'<div class="pchip{" pchipB" if i else ""}" data-layer="surface" data-el="side_{i + 1}">'
                        f'{_t(f"side{i + 1}_label", "label", sd.label, cls="sinkc", max_lines=2)}'
                        f'{_t(f"side{i + 1}_figure", "subhead", sd.figure, cls="msval", max_lines=1)}'
                        + "".join(_t(f"side{i + 1}_p{k + 1}", "body", p, max_lines=2) for k, p in enumerate(
                            [] if sd.figure else sd.points[:2])) + '</div>'
                        for i, sd in enumerate(s.sides[:2]))
        parts.append(f'<div class="pgrid">{chips}</div>')
    elif s.cells:
        parts.append(_points(s, [c.title for c in s.cells[:4]], "cell", max_lines=2))
    elif s.points:
        cs = 40 * u
        parts.append('<div class="clist" data-layer="surface" data-el="checklist">' + "".join(
            f'<div class="crow body" data-step="{i + 1}" data-layer="typography" data-el="item_{i + 1}" data-text="1" data-fit '
            f'data-max-lines="2"><span class="cmark" data-layer="surface">{_check_svg(cs)}</span><span>{E(t)}</span>'
            f'</div>' for i, t in enumerate(s.points[:3])) + "</div>")
    if s.body:
        parts.append(_t("body", "body", s.body, cls="muted", max_lines=3))
    col = (f'<div class="col" data-fit-box="text" style="{_box(z["x0"], z["y0"], z["w"], fy - z["y0"])}'
           f'justify-content:flex-start;gap:{_px(26 * u)}">{"".join(parts)}</div>')
    return beside + col + _foot(s, z, z["x0"], z["w"])


def _video_extras(s: PageSpec) -> str:
    out = []
    u = _u(s)
    if s.presenter and not (s.presenter_full or s.presenter_framed):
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
    from brain_nexus.media.creative import layouts as L
    from brain_nexus.media.creative import photo as PH

    s.placed.clear()
    s.backdrop = False
    if s.shot is None and s.family not in L.FAMILY:
        raise ValueError(f"unknown layout family {s.family}")
    u = _u(s)
    p = s.palette
    css_vars = ";".join(f"{k}:{v}" for k, v in p.css_vars().items())
    z = _zones(s)
    if s.shot is not None or s.cards:
        from brain_nexus.media.creative import cards as CA
        from brain_nexus.media.creative import shots as SH
    family = (PH.presenter_full if s.presenter_full else PH.presenter_framed if s.presenter_framed else L.presenter_card if (s.video and s.presenter and _aspect(s) != "16:9")
              else L.thumbnail if s.thumb else L.FAMILY[s.family])
    if s.shot is not None:
        body = f'<div class="shot">{SH.page(s)}</div>'
    elif s.cards:
        body = f'<div class="shot cards">{CA.page(s) or family(s, z)}</div>'
    else:
        body = family(s, z) + (_video_extras(s) if s.video else "")
    covers = s.backdrop or any(q["box"]["y"] + q["box"]["h"] > s.height * 0.95 for q in s.placed)
    if _aspect(s) == "9:16" and s.safe["bottom_px"] > 0.15 * s.height and not covers and not s.presenter_full and s.shot is None and not s.cards:
        # the platform's own controls cover this strip (and a video's captions sit in it): a quiet colour, no content
        body = L.base_strip(s, s.safe["bottom_px"] - 22 * u) + body
    radius = 26 * u
    css = f"""
{s.fonts.css(hindi=s.language == 'hi')}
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
.caption{{color:var(--ink-muted)}} .disclaimer{{color:var(--ink-muted);text-wrap:balance}}
.label{{color:var(--ink)}}
mark{{background:linear-gradient(transparent 74%,color-mix(in srgb,var(--accent) 78%,transparent) 74%,
 color-mix(in srgb,var(--accent) 78%,transparent) 94%,transparent 94%);color:inherit;padding:0 0.04em}}
.grp{{display:flex;flex-direction:column}}
.cellrow .cellnum{{font-size:{_px(44 * u)};min-width:{_px(92 * u)}}}
.kick{{display:flex;align-items:center;gap:{_px(16 * u)}}}
.kbar{{display:inline-block;width:{_px(46 * u)};height:{_px(6 * u)};background:var(--accent);border-radius:{_px(3 * u)}}}
.points{{display:flex;flex-direction:column;gap:{_px(16 * u)}}}
.point{{display:flex;gap:{_px(18 * u)};align-items:baseline}}
.pnum{{color:var(--display);min-width:{_px(44 * u)};font-variant-numeric:tabular-nums;font-size:0.72em;font-weight:700}}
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
.cellnum{{color:var(--display);font-size:{_px(30 * u)};flex:0 0 auto}}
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
.myth{{opacity:1;border:{_px(3 * u)} dashed var(--rule)}} .myth .subhead{{color:var(--surface-ink);opacity:0.9}}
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
{L.css(s)}{PH.css(s)}{SH.css(s) if s.shot is not None or s.cards else ""}{CA.css(s) if s.cards else ""}
{_type_css(s)}
"""
    return (f"<!DOCTYPE html><html lang=\"{'hi' if s.language == 'hi' else 'en'}\"><head><meta charset=\"utf-8\">"
            f"<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; img-src data:; "
            f"font-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'\">"
            f"<style>{css}</style></head><body>"
            f'<div class="bg" data-layer="background" data-el="background"></div>{body}'
            f"<script>{_SCRIPT}</script></body></html>")


__all__ = ["Cell", "PageSpec", "Side", "overlay_opacity", "page_html"]
