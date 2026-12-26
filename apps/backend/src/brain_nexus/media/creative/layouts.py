"""The eight layout families, built around a picture of the idea (Mission 43 Lane B, beyond RC4; sandbox, pre-T00).

Every family starts from one *stage*: a full-bleed colour band that holds the kicker, the headline and the
illustration. In vertical and square frames the band runs across the top; in wide frames it is a sidebar. The rest
of the frame belongs to the content, which is sized to fill it (cards share the height; nothing floats in an empty
field). The picture is an own-drawn concept scene (``illustration``), an authorized provider image (arranged by
``photo``, which measures its colours before words stand on it), or, when neither fits, the abstract stand-in.

Layer rules (``html``): the band is ``artwork``; cards and the pictures inside them are ``surface`` (they are drawn
above the artwork layer); bars whose length is a verified ratio are ``chart``; words are ``typography``.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from brain_nexus.media.creative import html as H
from brain_nexus.media.creative import illustration as ill
from brain_nexus.media.creative import language as lang
from brain_nexus.media.creative import stills as ST
from brain_nexus.media.creative.html import PageSpec, _aspect, _box, _est_lines, _px, _size, _t, _u
from brain_nexus.media.creative.illustration import _n
from brain_nexus.media.creative.palette import contrast, ensure_contrast, luminance

LAYOUT_VERSION = "m44.3"  # a stored production of another version is repaired by a full render, never layer by layer
CALLOUT_MIN = 18.0  # px at 1080: a smaller diagram is shown without its labels
E = H.E


# ---- pictures ----------------------------------------------------------------------------------------------------
def drawn(s: PageSpec) -> bool:
    """A concept scene is drawn (not a provider image, not the abstract stand-in)."""
    return bool(s.scene) and not s.artwork_tones


def picture(s: PageSpec, x: float, y: float, w: float, h: float, *, size: float | None = None, cx: float = 0.5,
            ground: float | None = None, el: str = "artwork") -> str:
    """A box filled by the picture: the scene with its own backdrop, or the provider image / stand-in cropped to it."""
    if s.image is not None:
        from brain_nexus.media.creative import photo as PH

        return PH.place(s, x, y, w, h, el=el)[0]
    if not drawn(s):
        return H._artwork(s, x, y, w, h, el=el)
    side = size or min(w, h) * 0.96
    words = not s.thumb and side / 1000 * ill.CALLOUT_PX >= CALLOUT_MIN * _u(s)
    svg = ill.scene_svg(str(s.scene), s.palette, w, h, size=size, cx=cx, ground=ground, callouts=words)
    return f'<div class="art" data-layer="artwork" data-el="{el}" style="{_box(x, y, w, h)}">{svg}</div>'


def _on_ground(s: PageSpec, foot: str) -> str:
    """The fine print where it stands on the picture's own ground, which is darker (or lighter) than the page: its
    muted colour is corrected for that field."""
    c = ill.ink_for(s.palette)
    muted = s.palette.ink_muted
    for field in (c.bg, c.back):
        muted = ensure_contrast(muted, field, 4.7)[0]
    return f'<div style="display:contents;--ink-muted:{muted}">{foot}</div>'


def _spot(s: PageSpec, scene: str | None, size: float, el: str) -> str:
    """A small round picture of one point (surface layer: it sits on a card)."""
    if not scene:
        return ""
    inner = ill.scene_svg(scene, s.palette, 100, 100, size=88, backdrop=False)
    return (f'<span class="spot" data-layer="surface" data-el="{el}" style="width:{_px(size)};height:{_px(size)}">'
            f'{inner}</span>')


def _num(s: PageSpec, i: int, el: str, size: float) -> str:
    return (f'<span class="numdot" data-layer="surface" style="width:{_px(size)};height:{_px(size)}">'
            f'<span class="label" data-layer="typography" data-el="{el}" style="font-size:{_px(size * 0.42)}">'
            f'{i + 1}</span></span>')


# ---- the stage ---------------------------------------------------------------------------------------------------
@dataclass
class Stage:
    html: str  # band, picture and headline
    x: float  # the content box, down to the footer
    y: float
    w: float
    h: float
    foot: str


def _need(s: PageSpec, w: float, *, role: str, lines: int, body: str = "", k: float = 1.0) -> float:
    """Estimated height of the headline block at ``k`` x its type size."""
    u = _u(s)
    n = min(_est_lines(s.headline, _size(s, s.scale.level(role)) * k, w), lines)
    out = n * H._line_px(s, role) * k
    if s.kicker:
        out += H._line_px(s, "label") + 18 * u
    if body:
        out += 18 * u + min(_est_lines(body, _size(s, s.scale.level("body")), w, em=0.52), 4) * H._line_px(s, "body")
    return out * 1.06


def _headline(s: PageSpec, x: float, y: float, w: float, h: float, *, role: str, lines: int, just: str = "flex-start",
              body: str = "") -> str:
    base = _size(s, s.scale.level(role))
    k = next((k for k in (1.0, 0.92, 0.85, 0.78) if _need(s, w, role=role, lines=lines, body=body, k=k) <= h * 1.02), 0.78)
    st = "" if k == 1.0 else f"font-size:{_px(base * k)}"
    return (f'<div class="col" data-fit-box="head" style="{_box(x, y, w, h)}justify-content:{just};'
            f'gap:{_px(18 * _u(s))}">{H._kicker(s)}'
            f'{_t("headline", role, s.headline, max_lines=s.max_lines.get("headline", lines), inner=H._headline_html(s.headline, s.highlight), style=st)}'
            f'{_t("body", "body", body, max_lines=4)}</div>')


def stage(s: PageSpec, z: dict[str, float], *, lines: int = 4, role: str = "headline", min_band: float | None = None,
          body: str = "", side: str | None = None, dense: bool = False) -> Stage:
    """``min_band``: the smallest share of the height (tall) or width (wide) the band takes."""
    if s.cards:
        from brain_nexus.media.creative import cards as CA

        return CA.band_stage(s, dense=dense)
    u, W, H_ = _u(s), float(s.width), float(s.height)
    asp = _aspect(s)
    if s.presenter:  # a wide presenter scene: the presenter column on the right carries the picture
        px = s.presenter["x"] - 0.02 * W
        hh = min(_need(s, z["w"], role=role, lines=lines, body=body), z["h"] * 0.42)
        art = picture(s, px, 0, W - px, H_, size=(W - px) * 0.9)
        y = z["y0"] + hh + 26 * u
        return Stage(art + _headline(s, z["x0"], z["y0"], z["w"], hh, role=role, lines=lines, body=body), z["x0"], y,
                     z["w"], H._foot_top(s, z, z["w"]) - y, H._foot(s, z, z["x0"], z["w"]))
    if s.image is not None and asp == "9:16" and s.video:
        from brain_nexus.media.creative import photo as PH

        return PH.tall_stage(s, z, lines=lines, role=role, body=body, dense=dense)
    if s.image is not None:
        return _photo_stage(s, z, lines=lines, role=role, body=body, dense=dense)
    if asp == "16:9":
        bw = W * (min_band or 0.4)
        right = (side or ("right" if s.flip else "left")) == "right"
        bx = W - bw if right else 0.0
        pad = 48 * u
        tx = bx + (pad if right else z["x0"])
        tw = bw - pad - (W - z["x1"] if right else z["x0"])
        need = min(_need(s, tw, role=role, lines=lines, body=body), H_ * 0.56)
        room = (z["y1"] if s.video else H_) - (z["y0"] + need)  # a video's captions sit below the safe area
        cx0 = z["x0"] if right else bw + pad * 1.3
        cw = (W - bw - pad * 1.3 - z["x0"]) if right else z["x1"] - cx0
        if drawn(s):
            size = min(bw * 0.86, room * 1.0)
            art = picture(s, bx, 0, bw, H_, size=size, ground=(z["y0"] + need + min(room * 0.88, size * 0.93)) / H_)
            head = _headline(s, tx, z["y0"], tw, need, role=role, lines=lines, body=body)
        else:  # the image keeps its own area; the words stay on the plain field above it
            iy = z["y0"] + need + 30 * u
            art = picture(s, bx, iy, bw, H_ - iy)
            head = _headline(s, tx, z["y0"], tw, need, role=role, lines=lines, body=body)
        fy = H._foot_top(s, z, cw)
        return Stage(art + head, cx0, z["y0"], cw, fy - z["y0"], H._foot(s, z, cx0, cw))
    tw = W * 0.58 - z["x0"]
    need = _need(s, tw, role=role, lines=lines, body=body)
    base = {"9:16": 0.27, "4:5": 0.33, "1:1": 0.345}[asp] if min_band is None else min_band
    cap = 0.47
    if dense and asp == "9:16":  # a tall frame keeps its picture, but a long headline gives way to the chart
        cap = 0.3
    if dense and asp != "9:16":  # the content carries numbers or many parts: the band steps back
        base, cap = min(base, 0.27), (0.325 if asp == "1:1" else 0.32)
        tw = W * 0.64 - z["x0"]
        need = _need(s, tw, role=role, lines=lines, body=body)
    bh = max(H_ * base, min(z["y0"] + need + 40 * u, H_ * cap))
    top = z["y0"]
    hh = bh - top - (22 if dense else 30) * u
    if drawn(s):
        size = min(W * (0.41 if tw < W * 0.55 else 0.33), bh * (1.0 if asp != "9:16" else 0.92))
        art = picture(s, 0, 0, W, bh, size=size, cx=0.795 if tw < W * 0.55 else 0.83, ground=0.93)
        # the words keep their side: the picture is never mirrored behind them
    else:
        art = picture(s, W * 0.61, 0, W * 0.39, bh)
    head = _headline(s, z["x0"], top, tw, hh, role=role, lines=lines, just="center" if asp != "9:16"
                     else "flex-start", body=body)
    y = bh + 34 * u
    return Stage(art + head, z["x0"], y, z["w"], H._foot_top(s, z, z["w"]) - y, H._foot(s, z, z["x0"], z["w"]))


def _photo_stage(s: PageSpec, z: dict[str, float], *, lines: int, role: str, body: str, dense: bool) -> Stage:
    """The stage around a real picture: a full-width band (a column in wide frames) with the headline on it."""
    from brain_nexus.media.creative import photo as PH

    u, W, H_ = _u(s), float(s.width), float(s.height)
    asp = _aspect(s)
    assert s.image is not None
    if asp == "16:9":
        bw = W * 0.4
        right = s.flip
        bx = W - bw if right else 0.0
        pad = 48 * u
        tx, tw = bx + (pad if right else z["x0"]), bw - pad - (W - z["x1"] if right else z["x0"])
        need = min(_need(s, tw, role=role, lines=lines, body=body), H_ * 0.56)
        area = (0.0, 0.0, 1.0, (z["y0"] + need) / H_)
        view = s.image.crop(bw, H_, at=(0.5, (z["y0"] + need + H_) / 2 / H_), text=area, variant=s.variant)
        cx0 = z["x0"] if right else bw + pad * 1.3
        cw = (W - bw - pad * 1.3 - z["x0"]) if right else z["x1"] - cx0
        fy = H._foot_top(s, z, cw)
        if not view.holds_words:  # the subject would stand under the words or be cut: the picture keeps its own area
            iy = z["y0"] + need + 34 * u
            art, _ = PH.place(s, bx, iy, bw, H_ - iy, at=(0.5, 0.5),
                              css=f"border-radius:{_px(46 * u)} 0 0 0" if right else f"border-radius:0 {_px(46 * u)} 0 0")
            head = _headline(s, tx, z["y0"], tw, need, role=role, lines=lines, body=body)
            return Stage(art + head, cx0, z["y0"], cw, fy - z["y0"], H._foot(s, z, cx0, cw))
        crop = view.box
        art, _ = PH.place(s, bx, 0, bw, H_, crop=crop)
        sc = PH.scrim_for(s, PH._tones(s, crop, (bx, 0, bw, H_), (tx, z["y0"], tw, need)))
        shade = PH._gradient(s, sc, bx, 0, bw, H_, solid=(bx, 0, bw, z["y0"] + need), axis="y", fade=H_ * 0.2)
        head = PH._on(sc, _headline(s, tx, z["y0"], tw, need, role=role, lines=lines, body=body))
        return Stage(art + shade + head, cx0, z["y0"], cw, fy - z["y0"], H._foot(s, z, cx0, cw))
    low = s.video and bool(s.chart_svg)  # a square video: the chart needs the height more than the band
    if low:
        s = replace(s, kicker="")
    tw = min(z["w"], W * (0.8 if asp == "9:16" else 0.6))  # the words never reach the side of the subject
    need = _need(s, tw, role=role, lines=lines, body=body)
    base = {"9:16": 0.33, "4:5": 0.36, "1:1": 0.34}[asp]
    if dense:
        base = 0.22 if low else {"9:16": 0.3, "4:5": 0.31, "1:1": 0.29}[asp]
    bh = max(H_ * base, min(z["y0"] + need + 60 * u, H_ * (0.42 if not dense else 0.37)))
    hh = min(need, bh - z["y0"] * (1 if asp == "9:16" else 0.6) - 34 * u)
    ty = bh - 34 * u - hh  # the words close the band; the picture shows above and beside them
    view = min((s.image.crop(W, bh, at=(ax, 0.45), text=(0.0, ty / bh, (z["x0"] + tw) / W, hh / bh),
                             variant=s.variant) for ax in (0.8, 0.66)), key=lambda v: v.cost)
    y = bh + 32 * u
    if not view.holds_words:  # a tall subject in a wide band would lose its head: the picture stands beside the words
        px = W * 0.6
        tw = px - z["x0"] - 28 * u
        need = _need(s, tw, role=role, lines=lines, body=body)
        bh = max(H_ * base, min(z["y0"] + need + 40 * u, H_ * (0.42 if not dense else 0.36)))
        art, _ = PH.place(s, px, 0, W - px, bh, at=(0.5, 0.55), css=f"border-radius:0 0 0 {_px(46 * u)}")
        top = z["y0"]
        head = _headline(s, z["x0"], top, tw, bh - top - 20 * u, role=role, lines=lines, just="center"
                         if asp != "9:16" else "flex-end", body=body)
        y = bh + 32 * u
        return Stage(art + head, z["x0"], y, z["w"], H._foot_top(s, z, z["w"]) - y, H._foot(s, z, z["x0"], z["w"]))
    best = (view.box,)
    art, _ = PH.place(s, 0, 0, W, bh, crop=best[0])
    sc = PH.scrim_for(s, PH._tones(s, best[0], (0, 0, W, bh), (z["x0"], ty, tw, hh)))
    shade = PH._gradient(s, sc, 0, 0, W, bh, solid=(0, ty, W, bh - ty), axis="y", fade=bh * 0.5)
    head = PH._on(sc, _headline(s, z["x0"], ty, tw, hh, role=role, lines=lines, just="flex-end", body=body))
    return Stage(art + shade + head, z["x0"], y, z["w"], H._foot_top(s, z, z["w"]) - y, H._foot(s, z, z["x0"], z["w"]))


def _grown(text: str, w: float, h: float, base: float, line: float, *, up: float, lines: int = 4) -> float:
    """The largest size up to ``up`` x ``base`` at which a short line still fits ``w`` x ``h`` (estimate): a short
    message is set large instead of floating in an empty field."""
    k = up
    while k > 1.0:
        size = base * k
        longest = max((H._vis(x) for x in text.split()), default=1)
        if longest * size * 0.6 <= w and _est_lines(text, size, w, em=0.58) <= lines and _est_lines(
                text, size, w, em=0.58) * size * line <= h:
            return size
        k -= 0.05
    return base


def _panel(s: PageSpec) -> tuple[str, str]:
    """A solid emphasis colour and the ink that reads on it (at least 4.5:1)."""
    p = s.palette
    if luminance(p.background) < 0.2:
        return p.accent, p.on_accent
    base = ill.ink_for(p).main
    return (base, "#FFFFFF") if contrast("#FFFFFF", base) >= 4.5 else (p.accent, p.on_accent)


# ---- families ----------------------------------------------------------------------------------------------------
def _is_diagram(s: PageSpec) -> bool:
    return s.scene in ill.DIAGRAMS and drawn(s) and not s.thumb and not s.presenter


def explainer(s: PageSpec, z: dict[str, float]) -> str:
    """A labelled diagram as the hero, large enough to read its labels; the statement above, the points below it."""
    u, W, H_ = _u(s), float(s.width), float(s.height)
    asp = _aspect(s)
    pts = s.points[:3]
    if asp == "16:9":
        right = s.composition not in ("art_left", "offset_diagonal")
        aw = W * 0.5
        art = picture(s, W - aw if right else 0, 0, aw, H_, size=min(aw * 0.94, H_ * 0.86))
        x = z["x0"] if right else aw + 60 * u
        w = (W - aw - 60 * u - x) if right else z["x1"] - x
        fy = H._foot_top(s, z, w)
        rows = _point_rows(s, pts)
        col = (f'<div class="col" data-fit-box="text" style="{_box(x, z["y0"], w, fy - z["y0"])}justify-content:center;'
               f'gap:{_px(28 * u)}">{H._kicker(s)}'
               f'{_t("headline", "headline", s.headline, max_lines=5, inner=H._headline_html(s.headline, s.highlight), style=f"font-size:{_px(_size(s, s.scale.level("headline")) * 1.12)}")}'
               f'{_t("body", "body", s.body, cls="muted", max_lines=5)}{rows}</div>')
        return art + col + H._foot(s, z, x, w)
    x, w, fy = z["x0"], z["w"], H._foot_top(s, z, z["w"])
    lev, body_px = s.scale.level("headline"), _size(s, s.scale.level("body"))
    line = H._line_px(s, "body")
    y0 = z["y0"]
    for up, said in ((1.3, s.body), (1.0, s.body), (1.0, "" if pts else s.body)):  # a small frame drops the body copy
        head = _grown(s.headline, w, H_ * 0.2, _size(s, lev) * (1.15 if up > 1 else 1.0), H._lh(s, lev), up=up, lines=3)
        top_h = (min(_est_lines(s.headline, head, w, em=0.54), 3) * head * H._lh(s, lev) * 1.06
                 + (H._line_px(s, "label") + 24 * u if s.kicker else 0))
        low_h = min(_est_lines(said, body_px, w), 3) * line if said else 0
        if pts:
            cw = (w - 22 * u * (len(pts) - 1)) / len(pts)
            low_h += max(min(_est_lines(p, body_px, cw, em=0.6), 2) for p in pts) * line + 20 * u + (22 * u if said else 0)
        ay = y0 + top_h + 30 * u
        ah = fy - 26 * u - low_h * 1.08 - 16 * u - ay
        if ah >= H_ * 0.3:
            break
    size = min(W * 0.95, ah * 1.24)  # a diagram fills 0.13..0.86 of its square: only its margins are cropped
    art = picture(s, 0, ay, W, ah, size=size, ground=0.5 + (ill.G / 1000 - 0.495) * size / ah)
    ly = ay + ah + 26 * u
    parts = [f'<div class="col" data-fit-box="head" style="{_box(x, z["y0"], w, top_h)}gap:{_px(20 * u)}">{H._kicker(s)}'
             f'{_t("headline", "headline", s.headline, max_lines=3, inner=H._headline_html(s.headline, s.highlight), style=f"font-size:{_px(head)}")}</div>']
    cols = "".join(f'<div class="xcol" data-step="{i + 1}" data-layer="surface" data-el="point_box_{i + 1}">'
                   f'{_t(f"point_{i + 1}", "body", p, max_lines=2, cls="strongish")}</div>' for i, p in enumerate(pts))
    low = _t("body", "body", said, cls="muted", max_lines=3) + (f'<div class="xcols">{cols}</div>' if pts else "")
    if low:
        parts.append(f'<div class="col" data-fit-box="text" style="{_box(x, ly, w, fy - ly)}gap:{_px(22 * u)};'
                     f'justify-content:center">{low}</div>')
    return art + "".join(parts) + H._foot(s, z, x, w)


def _point_rows(s: PageSpec, pts: list[str]) -> str:
    return "".join(f'<div class="crow body" data-step="{i + 1}" data-layer="typography" data-el="point_{i + 1}" data-text="1" data-fit '
                   f'data-max-lines="2"><span class="pbar" data-layer="surface"></span><span>{E(p)}</span></div>'
                   for i, p in enumerate(pts))


def editorial(s: PageSpec, z: dict[str, float]) -> str:
    """The idea as a large picture, the statement beside or under it, up to three short points."""
    if s.image is not None and not s.presenter:
        from brain_nexus.media.creative import photo as PH

        return PH.compose(s, z)
    if _is_diagram(s):
        return explainer(s, z)
    u, W, H_ = _u(s), float(s.width), float(s.height)
    asp = _aspect(s)
    pts = s.points[:3]
    if asp == "16:9" and not s.presenter:
        aw = W * 0.47
        right = s.composition != "art_left"
        art = picture(s, W - aw if right else 0, 0, aw, H_, size=min(aw * 0.96, H_ * 0.84))
        x = z["x0"] if right else aw + 60 * u
        w = (W - aw - 60 * u - x) if right else z["x1"] - x
        y, fy = z["y0"], H._foot_top(s, z, w)
        foot = H._foot(s, z, x, w)
    else:
        top = s.composition != "art_right" or asp == "9:16"
        fy = H._foot_top(s, z, z["w"])
        x, w = z["x0"], z["w"]
        need = _need(s, w, role="display", lines=4, body=s.body) + (len(pts) * (H._line_px(s, "body") + 20 * u)
                                                                    + 30 * u if pts else 0)
        room = (fy - z["y0"]) if not top else fy
        ah = max(H_ * (0.24 if s.video and pts else 0.32), min(H_ * 0.56, room - need - 40 * u))
        size = min(W * 0.9, ah * 1.02)
        if s.presenter:
            art, y = "", z["y0"]
        elif top:
            art, y = picture(s, 0, 0, W, ah, size=size, ground=0.92), ah + 38 * u
        else:  # words first, the picture closes the frame above the footer
            art, y = picture(s, 0, fy - ah, W, ah, size=size, ground=0.92), z["y0"]
            fy = fy - ah - 26 * u
        foot = H._foot(s, z, x, w)
    disp = s.scale.level("display")
    dsize = _size(s, disp)
    full = (_need(s, w, role="display", lines=5, body=s.body)
            + (len(pts) * (H._line_px(s, "body") + 26 * u) + 26 * u if pts else 0))
    if full > fy - y:
        dsize *= max(0.72, 1 - (full - (fy - y)) / max(1.0, _need(s, w, role="display", lines=5)) * 1.1)
    rows = _point_rows(s, pts)
    col = (f'<div class="col" data-fit-box="text" style="{_box(x, y, w, fy - y)}justify-content:center;'
           f'gap:{_px(26 * u)}">{H._kicker(s)}'
           f'{_t("headline", "display", s.headline, max_lines=s.max_lines.get("headline", 5), inner=H._headline_html(s.headline, s.highlight), style=f"font-size:{_px(dsize)}")}'
           f'{_t("body", "body", s.body, cls="muted", max_lines=5)}'
           + (f'<div class="clist" data-layer="surface">{rows}</div>' if rows else "") + '</div>')
    return art + col + foot


def data_hero(s: PageSpec, z: dict[str, float]) -> str:
    u = _u(s)
    st = stage(s, z, lines=4, dense=bool(s.chart_svg))
    asp = _aspect(s)
    # little height (also a tall video, whose lower part belongs to the captions): the chart needs it more than the caption
    small = bool(s.chart_svg) and (asp in ("1:1", "16:9") or (asp == "9:16" and s.video))
    # beside a real picture the chart takes the room of the second line of words (its legend names the same amounts)
    small = small or (bool(s.chart_svg) and s.image is not None and asp == "4:5")
    lrole = "body" if small and asp == "4:5" else "subhead"
    fig = (f'<div class="figwrap" data-layer="typography" data-el="figure_block">'
           f'{_t("figure", "figure", s.figure, max_lines=1)}{_t("figure_label", lrole, s.figure_label, max_lines=2)}'
           f'{_t("figure_caption", "body", "" if small else s.figure_caption, cls="muted", max_lines=2)}</div>')
    fh = H._line_px(s, "figure") + min(_est_lines(s.figure_label, _size(s, s.scale.level(lrole)), st.w, em=0.5), 2) \
        * H._line_px(s, lrole) + (min(_est_lines(s.figure_caption, _size(s, s.scale.level("body")), st.w, em=0.5), 2)
                                      * H._line_px(s, "body") if s.figure_caption and not small else 0) + 26 * u
    if small and asp not in ("16:9", "4:5"):  # little height: the label stands beside the figure, the chart gets the room
        fig = (f'<div class="figwrap" data-layer="typography" data-el="figure_block" style="display:flex;flex-direction:row;'
               f'align-items:center;gap:{_px(28 * u)}">{_t("figure", "figure", s.figure, max_lines=1, style="flex:0 0 auto")}'
               f'{_t("figure_label", "body", s.figure_label, max_lines=3, cls="grow")}</div>')
        beside = st.w - H._vis(s.figure) * _size(s, s.scale.level("figure")) * 0.62 - 28 * u
        rows = min(3, _est_lines(s.figure_label, _size(s, s.scale.level("body")), max(beside, 1), em=0.55))
        if rows > 2:  # a long figure leaves its label a narrow column: the figure gives way, not the small words
            fig = fig.replace('style="flex:0 0 auto"', f'style="flex:0 0 auto;font-size:{_px(_size(s, s.scale.level("figure")) * 0.8)}"')
        fh = max(H._line_px(s, "figure"), rows * H._line_px(s, "body")) + 8 * u
    fh = min(fh, st.h * 0.5) if s.chart_svg else st.h
    first = s.composition != "chart_first" or asp == "16:9" or not s.chart_svg
    ch_h = st.h - fh - 22 * u
    fy, cy = (st.y, st.y + fh + 22 * u) if first else (st.y + ch_h + 22 * u, st.y)
    box = (f'<div class="col" data-fit-box="text" style="{_box(st.x, fy, st.w, fh)}'
           f'justify-content:center">{fig}</div>')
    pad = (12 if s.video else 18 if small else 26) * u
    card = (f'<div class="card" data-layer="surface" data-el="chart_card" style="{_box(st.x, cy, st.w, ch_h)}"></div>'
            + H._chart(s, st.x + pad, cy + pad, st.w - 2 * pad, ch_h - 2 * pad)) if s.chart_svg else ""
    return st.html + box + card + st.foot


def poster(s: PageSpec, z: dict[str, float]) -> str:
    """One statement at full size over the whole band, the picture large beside or under it."""
    if s.image is not None and not s.presenter:
        from brain_nexus.media.creative import photo as PH

        return PH.compose(s, z)
    if _is_diagram(s):
        return explainer(s, z)
    u, W, H_ = _u(s), float(s.width), float(s.height)
    asp = _aspect(s)
    big = _size(s, s.scale.level("display")) * (1.12 if asp != "16:9" else 1.2)
    big = _grown(s.headline, z["w"] * (0.54 if asp == "16:9" else 1.0), H_ * (0.5 if asp == "16:9" else 0.34), big,
                 H._lh(s, s.scale.level("display")), up=1.45)
    room = H._foot_top(s, z, z["w"]) - z["y0"]
    low = 0.72 * _size(s, s.scale.level("display"))
    while (H._poster_need(s, z["w"] * (0.54 if asp == "16:9" else 1.0), big) > room * (0.95 if asp == "16:9" else 0.62)
           and big * 0.93 > low):
        big *= 0.93
    comp = s.composition
    centred = comp == "centered_axis" and asp != "16:9"
    if asp == "16:9":
        tw = z["w"] * 0.54
        right = comp != "offset_diagonal"
        x = z["x0"] if right else z["x1"] - tw
        art = (picture(s, 0, 0, W, H_, size=min(W * 0.42, H_ * 0.82), cx=0.76 if right else 0.23)
               if drawn(s) else picture(s, W * 0.6 if right else 0, 0, W * 0.4, H_))
        y, h, just = z["y0"], H._foot_top(s, z, tw) - z["y0"], "center"
        foot = H._foot(s, z, x, tw)
    else:
        x, tw = z["x0"], z["w"]
        fy = H._foot_top(s, z, tw)
        need = min(H._poster_need(s, tw, big), (fy - z["y0"]) * 0.62)
        room = fy - z["y0"] - need - 20 * u
        size = min(W * 0.84, room * 1.08)
        below = comp != "offset_diagonal"
        foot = H._foot(s, z, x, tw)
        if below:
            y, h, just = z["y0"], need, "flex-start"
            art = (picture(s, 0, 0, W, H_, size=size, cx=0.5 if centred else 0.6, ground=(fy - (26 if asp != "4:5" else 76) * u) / H_)
                   if drawn(s) else picture(s, 0, y + need + 24 * u, W, fy - y - need - 44 * u))
        else:
            y, h, just = fy - need, need, "flex-end"
            top = y - 20 * u
            size = min(W * 0.84, top * 1.02)
            art = (picture(s, 0, 0, W, top, size=size, ground=0.94) if drawn(s) else picture(s, 0, 0, W, top))
    align = "center" if centred else "flex-start"
    ta = "center" if centred else "left"
    col = (f'<div class="col" data-fit-box="text" style="{_box(x, y, tw, h)}justify-content:{just};align-items:{align};'
           f'gap:{_px(26 * u)}">{H._kicker(s)}'
           f'{_t("headline", "display", s.headline, max_lines=s.max_lines.get("headline", 5), inner=H._headline_html(s.headline, s.highlight), style=f"text-align:{ta};font-size:{_px(big)}")}'
           f'<div class="accentrule" data-layer="surface" data-el="poster_rule"></div>'
           f'{_t("body", "subhead", s.body, max_lines=3, style=f"text-align:{ta}")}</div>')
    return art + col + (_on_ground(s, foot) if drawn(s) else foot)


def framework(s: PageSpec, z: dict[str, float]) -> str:
    u = _u(s)
    cells = s.cells[:4] or [H.Cell(title=p) for p in s.points[:4]]
    n = len(cells)
    st = stage(s, z, dense=n > 3)
    grid = n == 4 and (_aspect(s) in ("16:9", "1:1") or (s.composition == "grid_2x2" and _aspect(s) != "9:16"))
    cols, rows = (2, 2) if grid else (1, n)
    g = 20 * u
    cw, chh = (st.w - g * (cols - 1)) / cols, (st.h - g * (rows - 1)) / rows
    out = []
    for i, c in enumerate(cells):
        x, y = st.x + (i % cols) * (cw + g), st.y + (i // cols) * (chh + g)
        spot = min(chh * 0.74, chh - 48 * u, 150 * u) if not grid else min(chh * 0.32, 76 * u)
        scene = s.cell_scenes[i] if i < len(s.cell_scenes) and drawn(s) else None
        icon = _spot(s, scene, spot, f"cell_{i + 1}_pic") or _num(s, i, f"cell_{i + 1}_num", min(spot, 92 * u))
        tst = f"font-size:{_px(_size(s, s.scale.level('subhead')) * (0.88 if _aspect(s) != "9:16" else 1.0))}" if s.video and not grid else ""
        title = _t(f"cell_{i + 1}_title", "subhead", c.title, max_lines=2, style=tst)
        said = s.video and _aspect(s) == "9:16" and n > 2  # the voice says it; on a phone the line would be too small
        text = _t(f"cell_{i + 1}_text", "caption", "" if said else c.text, cls="sinkc", max_lines=3)
        if grid:  # the picture shares the title's line, so the copy keeps its size
            inner = (f'<div class="ctl" style="display:flex;gap:{_px(18 * u)};align-items:center">{icon}'
                     f'<div class="grow">{title}</div></div>{text}')
            d = f"flex-direction:column;justify-content:center;gap:{_px(14 * u)}"
        else:
            inner = f'{icon}<div class="grp grow" style="gap:{_px(8 * u)}">{title}{text}</div>'
            d = f"flex-direction:row;align-items:center;gap:{_px(24 * u)}"
        out.append(f'<div class="cell" data-step="{i + 1}" data-layer="surface" data-el="cell_{i + 1}" style="{_box(x, y, cw, chh)}">'
                   f'<div class="cellin" data-fit-box="cell_{i + 1}" data-fit-group="cells" style="inset:{_px(16 * u)} '
                   f'{_px(26 * u)};{d}">{inner}</div></div>')
    return st.html + "".join(out) + st.foot


def comparison(s: PageSpec, z: dict[str, float]) -> str:
    u = _u(s)
    sides = s.sides[:2]
    st = stage(s, z, dense=True)
    asp = _aspect(s)
    vrole = "caption" if any(sd.figure for sd in sides) else "body"
    vlines = min(3, max(1, _est_lines(s.body, _size(s, s.scale.level(vrole)), st.w, em=0.52))) if s.body else 0
    vh = vlines * H._line_px(s, vrole) + (24 * u if s.body else 0)
    if asp == "9:16" and s.video and s.body and st.h - vh < 380 * u:  # the voice says it: the two sides need the room
        s, vh = replace(s, body=""), 0.0
    h = st.h - vh
    g = 24 * u
    rows = asp == "9:16"
    out = []
    pics = [x for x in s.side_scenes if x] if drawn(s) else []
    ratios = [sd.ratio for sd in sides if sd.ratio is not None]
    for i, sd in enumerate(sides):
        if rows:
            bx, by, bw, bh = st.x, st.y + i * (h + g) / 2, st.w, (h - g) / 2
        else:
            bx, by, bw, bh = st.x + i * (st.w + g) / 2, st.y, (st.w - g) / 2, h
        role = "caption" if sd.figure or rows or asp == "16:9" else "body"
        pts = "".join(f'<div class="{role} sinkc sidept" data-layer="typography" data-el="side{i + 1}_p{k + 1}" '
                      f'data-text="1" data-fit data-max-lines="3">{E(p)}</div>' for k, p in enumerate(sd.points[:3]))
        text = (f'<div class="grp grow" style="gap:{_px(10 * u)}">'
                f'{_t(f"side{i + 1}_label", "subhead" if not sd.figure else "label", sd.label, max_lines=2)}'
                f'{_t(f"side{i + 1}_figure", "headline", sd.figure, cls="sidefig", max_lines=1)}'
                f'{_t(f"side{i + 1}_caption", "caption", sd.caption, cls="sinkc", max_lines=3)}{pts}</div>')
        vis, pw, ph = "", bw, 0.0
        if len(pics) == 2 and len(ratios) < 2:
            if rows:
                pw, ph = min(bh, bw * 0.4), bh
            else:
                ph = bh * (0.46 if asp == "4:5" else 0.38)
            svg = ill.scene_svg(pics[i], s.palette, pw, ph, size=min(pw * 0.96, ph * 1.0), ground=0.92)
            vis = (f'<div class="sidepic" data-layer="surface" data-el="side{i + 1}_pic" style="width:{_px(pw)};'
                   f'height:{_px(ph)}">{svg}</div>')
        elif len(ratios) == 2 and sd.ratio is not None:  # bar lengths are the verified ratio of the two figures
            r = max(0.0, min(1.0, sd.ratio))
            if rows or asp == "16:9" and bh < bw * 0.5:
                ph = 0.0
                text = (f'<div class="ctl" style="display:flex;align-items:center;justify-content:space-between;'
                        f'gap:{_px(18 * u)}"><div class="grow">'
                        f'{_t(f"side{i + 1}_label", "subhead", sd.label, max_lines=2)}</div>'
                        f'{_t(f"side{i + 1}_figure", "headline", sd.figure, cls="sidefig", max_lines=1, style="flex:0 0 auto")}</div>')
                text += (f'<div class="sbarwrap h" data-layer="surface"><div class="sbar{" sbarB" if i else ""}" '
                        f'data-layer="chart" data-el="side{i + 1}_bar" style="height:100%;width:calc(var(--p) * '
                        f'{r * 100:.2f}%)"></div></div>')
            else:
                ph = bh * 0.46
                vis = (f'<div class="sbarwrap" data-layer="surface" style="top:{_px(24 * u)};height:{_px(ph - 24 * u)}">'
                       f'<div class="sbar{" sbarB" if i else ""}" data-layer="chart" data-el="side{i + 1}_bar" '
                       f'style="width:36%;height:calc(var(--p) * {r * 100:.2f}%)"></div></div>')
        pad = (28 if rows or vis else 46) * u  # clear of the disc between the two sides
        if vis and not rows:
            tb = f'left:{_px(pad)};right:{_px(pad)};top:{_px(ph + 20 * u)};bottom:{_px(pad * 0.7)}'
        elif vis:
            tb = f'left:{_px(pw + 24 * u)};right:{_px(pad)};top:{_px(pad * 0.7)};bottom:{_px(pad * 0.7)}'
        elif not rows and len(ratios) == 2:  # a low card: label, figure and bar need its width; only the disc's side stays wide
            tight, inner = 24 * u, pad
            tb = (f'left:{_px(inner if i else tight)};right:{_px(tight if i else inner)};top:{_px(tight)};bottom:{_px(tight)}')
        else:
            tb = f'inset:{_px(pad)}'
        just = "flex-start" if vis and not rows else "center"
        out.append(f'<div class="side side{"AB"[i]}" data-layer="surface" data-el="side_{i + 1}" '
                   f'style="{_box(bx, by, bw, bh)}overflow:hidden">{vis}<div class="cellin" data-fit-box="side_{i + 1}" data-fit-group="sides" '
                   f'style="inset:auto;{tb};justify-content:{just};gap:{_px(16 * u)}">{text}</div></div>')
    vs = ""
    if len(sides) == 2:
        d = 76 * u
        vx, vy = (st.x + st.w - d * 1.4, st.y + h / 2 - d / 2) if rows else (st.x + st.w / 2 - d / 2,
                                                                            st.y + h * 0.23 - d / 2)
        vs = (f'<div class="vs" data-layer="surface" data-el="vs" style="{_box(vx, vy, d, d)}">'
              f'<span class="label" data-layer="typography" data-el="vs_t">{E(lang.label(s.language, "vs"))}</span></div>')
    verdict = (f'<div class="col" data-fit-box="verdict" style="{_box(st.x, st.y + h + 14 * u, st.w, vh - 14 * u)}'
               f'justify-content:center">{_t("body", vrole, s.body, max_lines=max(2, vlines))}</div>') if s.body else ""
    return st.html + "".join(out) + vs + verdict + st.foot


def _mark(size: float, ok: bool) -> str:
    d = ("M7 12.6l3.3 3.3L17.4 8.6" if ok else "M8 8l8 8M16 8l-8 8")
    return (f'<svg class="mfmark" width="{size:.0f}" height="{size:.0f}" viewBox="0 0 24 24" aria-hidden="true">'
            f'<circle cx="12" cy="12" r="11.5" fill="{"currentColor" if ok else "var(--rule)"}"/><path d="{d}" fill="none" '
            f'stroke="{"var(--panel)" if ok else "var(--surface-ink)"}" stroke-width="2.4" stroke-linecap="round" '
            f'stroke-linejoin="round"/></svg>')


def myth_fact(s: PageSpec, z: dict[str, float]) -> str:
    u = _u(s)
    st = stage(s, z, dense=_aspect(s) == "1:1" and len(s.headline) > 34)
    g = 22 * u
    if s.composition == "side_by_side" and _aspect(s) == "1:1":
        mb = (st.x, st.y, st.w * 0.42, st.h)
        fb = (st.x + st.w * 0.42 + g, st.y, st.w * 0.58 - g, st.h)
    else:
        mh = st.h * 0.34
        mb, fb = (st.x, st.y, st.w, mh), (st.x, st.y + mh + g, st.w, st.h - mh - g)
    mk = (46 if _aspect(s) == "1:1" else 58) * u
    inset = f"inset:{_px(16 * u)} {_px(32 * u)}"

    fs = f"font-size:{_px(_size(s, s.scale.level('headline')) * 0.84)}" if len(s.fact) > 62 else ""

    def lab(el: str, text: str, ok: bool) -> str:
        return (f'<div class="mflab"><span data-layer="surface">{_mark(mk, ok)}</span>'
                f'{_t(el, "label", text, max_lines=1, fit=False, style=f"font-size:{_px((H.SMALL_VIDEO_PX if s.video else 28) * u)}")}</div>')
    myth = (f'<div class="myth" data-layer="surface" data-el="myth_box" style="{_box(*mb)}"><div class="cellin" '
            f'data-fit-box="myth" style="{inset};justify-content:center;gap:{_px(14 * u)}">{lab("myth_label", lang.label(s.language, "myth"), False)}'
            f'{_t("myth", "subhead", s.myth, max_lines=5)}</div></div>')
    fact = (f'<div class="factp" data-layer="surface" data-el="fact_box" style="{_box(*fb)}"><div class="cellin" '
            f'data-fit-box="fact" style="{inset};justify-content:center;gap:{_px(16 * u)}">'
            f'{lab("fact_label", lang.label(s.language, "fact"), True)}{_t("fact", "headline", s.fact, max_lines=6, style=fs)}'
            f'{_t("body", "body", s.body, max_lines=4)}</div></div>')
    return st.html + myth + fact + st.foot


def checklist(s: PageSpec, z: dict[str, float]) -> str:
    u = _u(s)
    items = s.points[:6]
    n = max(1, len(items))
    st = stage(s, z, dense=n > 3)
    note = (min(2, _est_lines(s.body, _size(s, s.scale.level("body")), st.w - 60 * u, em=0.5)) * H._line_px(s, "body")
            + 34 * u) if s.body else 0.0
    g = 14 * u
    rh = min((st.h - note - (g if s.body else 0) - g * (n - 1)) / n, 190 * u)
    cs = min(56 * u, rh * 0.6)
    level = "subhead" if n <= 5 else "body"
    room = max(2, min(4, int((rh - 12 * u) / H._line_px(s, level))))  # as many lines as the row really has
    rows = "".join(
        f'<div class="cell" data-step="{i + 1}" data-layer="surface" data-el="row_{i + 1}" style="{_box(st.x, st.y + i * (rh + g), st.w, rh)}">'
        f'<div class="cellin" data-fit-box="row_{i + 1}" data-fit-group="rows" style="inset:{_px(6 * u)} {_px(26 * u)};flex-direction:row;'
        f'align-items:center;gap:{_px(22 * u)}"><span class="cmark">{H._check_svg(cs)}</span>'
        f'{_t(f"item_{i + 1}", level, t, cls="sinkc grow", max_lines=room)}</div></div>'
        for i, t in enumerate(items))
    y = st.y + n * rh + (n - 1) * g + g
    tail = (f'<div class="panel" data-step="{n + 1}" data-layer="surface" data-el="note" style="{_box(st.x, y, st.w, st.y + st.h - y)}">'
            f'<div class="cellin" data-fit-box="note" style="inset:{_px(12 * u)} {_px(30 * u)};justify-content:center">'
            f'{_t("body", "body", s.body, cls="onpanel", max_lines=3)}</div></div>') if s.body else ""
    return st.html + rows + tail + st.foot


def timeline(s: PageSpec, z: dict[str, float]) -> str:
    """Verified milestones as rows: when, a bar in true proportion, the value."""
    u = _u(s)
    ms = s.milestones[:6]
    n = max(1, len(ms))
    st = stage(s, z, dense=n > 4)
    vl = min(3, _est_lines(s.body, _size(s, s.scale.level("body")), st.w, em=0.5)) if s.body else 0
    vh = vl * H._line_px(s, "body") + (22 * u if vl else 0)
    g = 12 * u
    ratio = s.milestone_ratio
    if _aspect(s) == "9:16" and s.video and (st.h - vh - g * (n - 1)) / n < 90 * u:
        s, vh = replace(s, body=""), 0.0  # the voice says it; the rows have to be read on a phone
        if n > 4 and (st.h - g * (n - 1)) / n < 76 * u:
            keep = sorted({0, round((n - 1) / 3), round(2 * (n - 1) / 3), n - 1})
            ms, ratio, n = [ms[k] for k in keep], [ratio[k] for k in keep] if len(ratio) >= n else [], 4
    rh = min((st.h - vh - g * (n - 1)) / n, 170 * u)
    top = st.y + max(0.0, (st.h - vh - n * rh - (n - 1) * g) / 2)
    lw = st.w * (0.2 if _aspect(s) != "9:16" else 0.24)
    vsize = min(_size(s, s.scale.level("headline")), rh * 0.62)
    vw = min(st.w * 0.36, max(len(v) for _l, v in ms) * vsize * 0.62) if ms else st.w * 0.3
    bw = st.w - lw - vw - 30 * u
    out = []
    for i, (lab, val) in enumerate(ms):
        y = top + i * (rh + g)
        r = ratio[i] if i < len(ratio) else None
        last = i == n - 1
        out.append(f'<div class="ms row" data-fit-box="ms_{i + 1}" data-fit-group="ms" style="{_box(st.x, y, st.w, rh)}">'
                   f'<div style="flex:0 0 {_px(lw)};min-width:0">{_t(f"ms{i + 1}_lab", "subhead", H.when(lab), max_lines=1, style=f"font-size:{_px(vsize * 0.8)}")}</div>'
                   f'<div style="flex:1 1 auto"></div><div style="flex:0 0 {_px(vw)};min-width:0;text-align:right">'
                   f'{_t(f"ms{i + 1}_val", "headline", val, cls="msval", max_lines=1, style=f"font-size:{_px(vsize)}")}</div></div>')
        if r is not None:
            bh = min(rh * 0.5, 54 * u)
            out.append(f'<div class="mbarwrap" data-layer="surface" style="{_box(st.x + lw + 10 * u, y + (rh - bh) / 2, bw, bh)}">'
                       f'</div><div class="mbar{" mbarEnd" if last else ""}" data-layer="chart" data-el="ms{i + 1}_bar" '
                       f'style="left:{_px(st.x + lw + 10 * u)};top:{_px(y + (rh - bh) / 2)};height:{_px(bh)};'
                       f'width:calc(var(--p) * {_px(max(4.0, bw * max(0.0, min(1.0, r))))})"></div>')
    verdict = (f'<div class="col" data-fit-box="verdict" style="{_box(st.x, st.y + st.h - vh + 10 * u, st.w, vh - 10 * u)}'
               f'justify-content:center">{_t("body", "body", s.body, cls="muted", max_lines=3)}</div>') if s.body else ""
    return st.html + "".join(out) + verdict + st.foot


def thumbnail(s: PageSpec, z: dict[str, float]) -> str:
    """One short message, one picture, read at a glance in a feed: the picture fills its half of the frame."""
    if ST.of(s) is not None:  # a directed piece: a cover made like a poster
        return ST.page(s, z)
    if s.image is not None and not s.presenter:
        from brain_nexus.media.creative import photo as PH

        return PH.compose(s, z)
    u, W, H_ = _u(s), float(s.width), float(s.height)
    asp = _aspect(s)
    lv = s.scale.level("display")
    big = _size(s, lv) * 1.12
    big = _grown(s.headline, (W * 0.54 - z["x0"]) if asp == "16:9" else z["w"], H_ * (0.56 if asp == "16:9" else 0.3), big,
                 H._lh(s, lv), up=1.9)
    if asp == "16:9":
        tw = W * 0.54 - z["x0"]
        x, y = z["x0"], z["y0"]
        h = H._foot_top(s, z, tw) - y
        while H._est_lines(s.headline, big, tw, em=0.6) * big * H._lh(s, lv) + 70 * u > h and big > _size(s, lv) * 0.4:
            big *= 0.95  # a headline too long for its half of the frame gets smaller, not cut
        art = (picture(s, 0, 0, W, H_, size=min(W * 0.44, H_ * 0.96), cx=0.775, ground=0.93) if drawn(s)
               else picture(s, W * 0.56, 0, W * 0.44, H_))
        foot, just = H._foot(s, z, x, tw), "center"
    else:
        x, tw, y = z["x0"], z["w"], z["y0"]
        fy = H._foot_top(s, z, tw)
        # a headline too long for the words' part of the frame gets smaller, not cut
        while H._est_lines(s.headline, big, tw, em=0.6) * big * H._lh(s, lv) + 90 * u > (fy - y) * 0.6 and big > _size(s, lv) * 0.6:
            big *= 0.95
        need = min(max(H._poster_need(s, tw, big), H._est_lines(s.headline, big, tw, em=0.6) * big * H._lh(s, lv) + 90 * u),
                   (fy - y) * 0.6)
        size = min(W * 0.98, (fy - y - need) * 1.05)
        art = (picture(s, 0, 0, W, H_, size=size, ground=(fy - 24 * u) / H_) if drawn(s)
               else picture(s, 0, y + need + 20 * u, W, fy - y - need - 36 * u))
        h, foot, just = need, H._foot(s, z, x, tw), "flex-start"
    col = (f'<div class="col" data-fit-box="text" style="{_box(x, y, tw, h)}justify-content:{just};'
           f'align-items:flex-start;gap:{_px(22 * u)}">{H._kicker(s)}'
           f'{_t("headline", "display", s.headline, max_lines=s.max_lines.get("headline", 5), inner=H._headline_html(s.headline, s.highlight), style=f"font-size:{_px(big)}")}</div>')
    return art + col + (_on_ground(s, foot) if drawn(s) else foot)


def presenter_card(s: PageSpec, z: dict[str, float]) -> str:
    """A vertical presenter scene: the window on a stage of the item's picture colour, one card of content below."""
    p = s.presenter or {"x": 0, "y": 0, "w": 0, "h": 0}
    h = p["y"] + p["h"] * 0.62
    return (picture(s, 0, 0, s.width, h, size=p["w"] * 0.5) if not drawn(s) else
            f'<div class="art" data-layer="artwork" data-el="artwork" style="{_box(0, 0, s.width, h)}'
            f'background:{ill.ink_for(s.palette).bg}"></div>') + H._presenter_content(s, z)


def base_strip(s: PageSpec, h: float) -> str:
    """The strip a platform covers with its own controls: quiet hills in the stage colours, never content."""
    c, w = ill.ink_for(s.palette), float(s.width)
    k = 1 if s.flip else -1
    hills = "".join(
        f'<path d="M0 {_n(h * y)} C {_n(w * 0.28)} {_n(h * (y - k * a))} {_n(w * 0.62)} {_n(h * (y + k * a))} {_n(w)} '
        f'{_n(h * (y - k * a * 0.4))} V {_n(h + 2)} H 0 Z" fill="{f}"/>'
        for y, a, f in ((0.42, 0.2, c.back), (0.66, 0.16, ill.mix(c.back, c.ground, 0.55)), (0.86, 0.1, c.ground)))
    return (f'<div class="art" data-layer="artwork" data-el="artwork_base" style="{_box(0, s.height - h, w, h)}">'
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {_n(w)} {_n(h)}" preserveAspectRatio="none" '
            f'aria-hidden="true"><rect width="{_n(w)}" height="{_n(h)}" fill="{c.bg}"/>{hills}</svg></div>')


FAMILY = {"editorial_split": editorial, "data_hero": data_hero, "typographic_poster": poster,
          "framework_grid": framework, "comparison_split": comparison, "myth_fact": myth_fact,
          "checklist_card": checklist, "timeline_flow": timeline, ST.FAMILY: ST.page}


def css(s: PageSpec) -> str:
    u = _u(s)
    panel, on_panel = _panel(s)
    c = ill.ink_for(s.palette)
    return f"""
:root{{--panel:{panel};--on-panel:{on_panel};--stage:{c.bg}}}
.card,.panel{{position:absolute;border-radius:{_px(26 * u)}}} .card{{background:var(--surface);
 border:{_px(1.5 * u)} solid var(--rule)}} .panel{{background:var(--panel)}} .onpanel{{color:var(--on-panel)}}
.grow{{flex:1 1 auto!important;min-width:0}} .cellin>.grow{{flex-shrink:1!important}}
.spot{{flex:0 0 auto;display:inline-block;border-radius:50%;background:var(--stage);overflow:hidden}}
.spot svg{{display:block;width:100%;height:100%}}
.numdot{{flex:0 0 auto;display:inline-flex;align-items:center;justify-content:center;border-radius:50%;
 background:var(--accent)}} .numdot .label{{color:var(--on-accent);letter-spacing:0}}
.pbar{{flex:0 0 auto;width:{_px(28 * u)};height:{_px(8 * u)};border-radius:{_px(4 * u)};background:var(--accent)}}
.sidepic{{position:absolute;left:0;top:0}} .sidepic svg{{display:block;width:100%;height:100%}}
.side .subhead{{color:var(--surface-ink)}}
.factp{{position:absolute;background:var(--panel);border-radius:{_px(26 * u)};color:var(--on-panel)}}
.factp .label,.factp .headline,.factp .body{{color:var(--on-panel)}} .factp .mfmark{{color:var(--on-panel)}}
.mflab{{display:flex;align-items:center;gap:{_px(16 * u)}}} .mflab span{{display:inline-flex}}
.side>.sbarwrap{{position:absolute;left:0;right:0;width:auto;display:flex;align-items:flex-end;justify-content:center}}
.mbarwrap{{position:absolute;background:var(--rule);opacity:.35;border-radius:{_px(10 * u)}}}
.mbar{{position:absolute;background:var(--data-1);border-radius:{_px(10 * u)}}} .mbarEnd{{background:var(--accent)}}
.ms.row{{gap:{_px(14 * u)}}}
.xcols{{display:flex;gap:{_px(22 * u)};width:100%}}
.xcol{{flex:1 1 0;min-width:0;border-top:{_px(6 * u)} solid var(--accent);padding-top:{_px(14 * u)}}}
.strongish{{font-weight:640}}
{ST.css(s)}"""


__all__ = ["CALLOUT_MIN", "FAMILY", "LAYOUT_VERSION", "css", "drawn", "picture", "presenter_card", "stage", "thumbnail"]
