"""The thing a scene talks about, drawn large into the place behind its words (Mission 45, beyond RC4; sandbox, pre-T00).

A film without photographs used to be pages of type on a tinted field: the lower third stood empty and no page showed
what it was about. Here every scene gets one drawn object, chosen from its own words (a tap for "open the taps", two
drives for "a second copy"), else from its category. The first page of a scene shows the object whole, the next one
the same object from closer, as a camera would. The drawings are those of ``illustration`` and the ones
below; the same rules hold: no text, digits, currency, prices, people, faces, logos or screens copied from an interface,
in the brand's colours only.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace

from brain_nexus.media.creative import illustration as ill
from brain_nexus.media.creative.illustration import G, Ink, circ, ell, ink_for, path, poly, rect, shadow
from brain_nexus.media.creative.palette import Palette, mix


def _halo(c: Ink, r: float = 390, y: float = 480) -> str:
    return circ(500, y, r, c.back)


# ---- the objects that were missing ----------------------------------------------------------------------------------
def _window(c: Ink) -> str:
    """A window with daylight falling onto the floor, a curtain at its side."""
    out = [_halo(c), poly([(300, 700), (700, 700), (900, 880), (420, 880)], c.acc_l, 'fill-opacity="0.45"'),
           rect(250, 120, 500, 580, c.main, 18), rect(278, 148, 444, 524, c.sec_l, 6)]
    out += [circ(600, 280, 66, c.acc), circ(600, 280, 96, c.acc, 'fill-opacity="0.22"'),
            path("M278 560Q390 470 500 548T722 520V672H278Z", c.leaf), path("M278 612Q420 540 560 610T722 590V672H278Z", c.leaf_d),
            rect(488, 148, 24, 524, c.main), rect(278, 398, 444, 22, c.main), rect(220, 690, 560, 34, c.main_l, 8),
            poly([(300, 148), (420, 148), (278, 420), (278, 200)], "#FFFFFF", 'fill-opacity="0.28"')]
    for x, s in ((205, 1), (795, -1)):
        out.append(path(f"M{x - 45 * s} 96H{x + 95 * s}C{x + 80 * s} 300 {x + 20 * s} 420 {x - 4 * s} 470C{x + 20 * s} 560 {x + 40 * s} 660 {x + 46 * s} 760H{x - 45 * s}Z", c.acc)
                   + path(f"M{x - 5 * s} 100C{x - 5 * s} 280 {x - 14 * s} 400 {x - 24 * s} 466M{x + 45 * s} 100C{x + 36 * s} 260 {x + 8 * s} 390 {x - 12 * s} 460", stroke=c.acc_d, sw=8)
                   + rect(x - 45 if s > 0 else x - 5, 452, 50, 30, c.acc_d, 8))
    out.append(rect(120, 74, 760, 26, c.main_d, 13) + circ(120, 87, 24, c.main_d) + circ(880, 87, 24, c.main_d))
    return "".join(out)


def _tap(c: Ink) -> str:
    """A kitchen tap with running water over a basin."""
    steel, steel_d, steel_l = c.sec, c.sec_d, c.sec_l
    return (_halo(c) + shadow(500, 400, c)
            + path("M300 640V330Q300 160 460 160Q620 160 620 330V390", stroke=steel, sw=84)
            + path("M282 640V330Q282 142 460 142", stroke=steel_l, sw=16) + rect(560, 376, 120, 48, steel_d, 12)
            + path("M588 424H652L644 720H596Z", c.main_l, extra='fill-opacity="0.85"') + rect(606, 430, 10, 280, "#FFFFFF", 5, 'fill-opacity="0.6"')
            + rect(210, 600, 180, 64, steel_d, 14) + rect(196, 470, 36, 90, c.acc_d, 12) + path("M300 470L170 430", stroke=c.acc, sw=48) + circ(300, 470, 46, steel_d)
            + ell(620, 716, 110, 20, "#FFFFFF", 'fill-opacity="0.75"')
            + path("M110 664H890V700Q890 860 730 860H270Q110 860 110 700Z", c.main) + path("M110 664H890V700H110Z", c.main_l)
            + path("M700 860H730Q890 860 890 700H810Q810 820 700 860Z", c.main_d, extra='fill-opacity="0.6"')
            + "".join(circ(x, y, r, c.main_l) for x, y, r in ((520, 640, 14), (736, 610, 18), (708, 560, 10), (548, 590, 9))))


def _contract(c: Ink) -> str:
    """A contract with a signature and the pen that wrote it, a key lying on it."""
    lines = "".join(rect(310, 300 + 46 * k, w, 16, c.sec_l, 8) for k, w in enumerate((390, 360, 390, 300, 380, 340)))
    return (_halo(c) + ell(500, 868, 330, 26, c.ground, 'fill-opacity="0.75"')
            + f'<g transform="rotate(-5 500 500)">{rect(262, 128, 500, 730, c.sec, 22)}{rect(244, 112, 500, 730, c.paper, 22)}'
            + rect(310, 180, 230, 34, c.main, 10) + rect(310, 232, 130, 16, c.acc, 8) + lines
            + rect(310, 612, 170, 3, c.sec_d) + path("M322 742c30-70 58-80 56-40s-30 60-16 24 50-70 62-38 10 40 30 10 30-26 44-6", stroke=c.main, sw=11)
            + rect(310, 772, 250, 6, c.sec_d, 3) + circ(650, 724, 54, c.acc) + path("M626 726l18 18 32-36", stroke=c.paper, sw=13)
            + "".join(poly([(650 + 40 * s, 760), (650 + 14 * s, 772), (650 + 20 * s, 836), (650 + 34 * s, 820), (650 + 54 * s, 826)], c.acc_d) for s in (-1, 1)) + "</g>"
            + '<g transform="translate(592 700) rotate(-52)">' + poly([(-8, 0), (54, -26), (54, 26)], c.acc_l) + poly([(-8, 0), (16, -10), (16, 10)], c.main_d)
            + rect(54, -28, 300, 56, c.main) + rect(54, -28, 300, 18, c.main_l, extra='fill-opacity="0.7"') + rect(110, -28, 26, 56, c.acc) + rect(340, -28, 60, 56, c.main_d, 20)
            + rect(230, -46, 150, 16, c.acc, 8) + "</g>")


def _drives(c: Ink) -> str:
    """Two drives, the second a copy of the first, kept at a distance."""
    def drive(x: float, y: float, w: float, a: str, b: str, d: str, lit: str) -> str:
        out = []
        for k in range(3):
            yy = y - 190 * (k + 1)
            out.append(rect(x, yy, w, 170, a, 22) + rect(x, yy, w, 40, b, 20, 'fill-opacity="0.65"') + rect(x + w - 60, yy, 60, 170, d, 22, 'fill-opacity="0.45"')
                       + circ(x + 56, yy + 96, 20, lit) + circ(x + 112, yy + 96, 12, b)
                       + "".join(rect(x + w - 190 + 34 * n, yy + 70, 14, 56, d, 7) for n in range(4)))
        return "".join(out)
    return (_halo(c, 410) + shadow(265, 230, c) + shadow(745, 200, c) + drive(70, G, 380, c.main, c.main_l, c.main_d, c.acc)
            + f'<g transform="translate(745 {G}) scale(0.86) translate(-745 -{G})">{drive(550, G, 380, c.acc, c.acc_l, c.acc_d, c.paper)}</g>'
            + path("M262 190C330 70 600 60 716 250", stroke=c.main, sw=20, extra='stroke-dasharray="2 44"') + path("M672 214L722 262 748 196", stroke=c.main, sw=20))


def _night(c: Ink) -> str:
    """A bed under a moon."""
    return (circ(500, 470, 400, c.main) + circ(500, 470, 400, c.main_d, 'fill-opacity="0.35"') + circ(660, 260, 96, c.acc_l) + circ(620, 236, 84, mix(c.main, c.main_d, 0.35))
            + "".join(circ(x, y, r, c.paper) for x, y, r in ((300, 220, 9), (420, 160, 6), (250, 360, 6), (780, 420, 7), (520, 330, 5), (390, 300, 5)))
            + shadow(500, 440, c) + rect(70, 420, 50, 440, c.sec_d, 16) + rect(880, 590, 46, 270, c.sec_d, 16) + rect(90, 690, 820, 110, c.sec, 14)
            + rect(120, 610, 770, 110, c.paper, 30) + path("M150 612Q160 520 262 520H330Q400 520 400 612Z", c.paper) + path("M262 520H330Q400 520 400 612H350Q352 540 262 520Z", c.sec_l)
            + path("M360 720V640Q360 560 470 566L760 600Q890 620 890 720V750H360Z", c.acc) + path("M360 720V640Q360 560 470 566L520 572Q440 600 440 720V750H360Z", c.acc_l)
            + path("M600 584Q560 650 590 748M740 600Q700 660 730 748", stroke=c.acc_d, sw=9))


def _phone(c: Ink) -> str:
    """A phone lying face down in a drawer: put away, silent."""
    return (_halo(c) + shadow(500, 420, c)
            + '<g transform="rotate(-9 500 420)">' + rect(330, 60, 330, 600, c.main_d, 52) + rect(344, 74, 302, 572, c.main, 44)
            + rect(374, 108, 116, 128, c.main_d, 34) + circ(412, 148, 26, c.sec_l) + circ(412, 148, 12, c.main_d) + circ(454, 200, 22, c.sec_l) + circ(454, 200, 10, c.main_d)
            + poly([(500, 74), (646, 74), (646, 330), (560, 646), (430, 646)], "#FFFFFF", 'fill-opacity="0.09"') + "</g>"
            + path("M716 130c60 20 96 70 96 128M700 200c30 12 48 36 48 66", stroke=c.acc, sw=20) + path("M690 330L850 110", stroke=c.main, sw=20)
            + rect(90, 560, 820, 300, c.acc, 26) + rect(90, 560, 820, 46, c.acc_d, 20, 'fill-opacity="0.55"') + rect(130, 640, 740, 180, c.acc_l, 20, 'fill-opacity="0.5"')
            + rect(410, 704, 180, 44, c.main, 22) + rect(410, 704, 180, 16, c.main_l, 8))


def _clock(c: Ink) -> str:
    """An alarm clock."""
    return (_halo(c, 410) + shadow(500, 270, c) + path("M320 760L250 852M680 760L750 852", stroke=c.main_d, sw=44)
            + '<g transform="rotate(-34 500 520)">' + path("M400 190a100 84 0 0 1 200 0Z", c.acc) + rect(488, 180, 24, 60, c.main_d) + "</g>"
            + '<g transform="rotate(34 500 520)">' + path("M400 190a100 84 0 0 1 200 0Z", c.acc) + rect(488, 180, 24, 60, c.main_d) + "</g>"
            + rect(486, 120, 28, 90, c.main_d, 10) + rect(450, 100, 100, 34, c.main_d, 17)
            + circ(500, 520, 318, c.main) + path("M500 202a318 318 0 0 1 0 636Z", c.main_d, extra='fill-opacity="0.4"') + circ(500, 520, 254, c.paper)
            + "".join(f'<g transform="rotate({k * 30} 500 520)">{rect(492, 288, 16, 46 if k % 3 == 0 else 24, c.main if k % 3 == 0 else c.sec_l, 8)}</g>' for k in range(12))
            + path("M500 520V360", stroke=c.main, sw=24) + path("M500 520L612 588", stroke=c.acc, sw=20) + circ(500, 520, 24, c.main_d))


def _lock(c: Ink) -> str:
    """A closed padlock with its key."""
    return (_halo(c) + shadow(470, 300, c) + path("M320 470V330Q320 170 470 170T620 330V470", stroke=c.sec_d, sw=70) + path("M304 470V330Q304 154 470 154", stroke=c.sec_l, sw=14)
            + rect(210, 440, 520, 420, c.main, 56) + path("M470 440H674Q730 440 730 496V804Q730 860 674 860H470Z", c.main_d, extra='fill-opacity="0.5"') + rect(210, 440, 520, 60, c.main_l, 30, 'fill-opacity="0.45"')
            + circ(470, 610, 56, c.paper) + path("M446 630H494L510 748H430Z", c.paper)
            + '<g transform="translate(790 640) rotate(62)">' + circ(0, 0, 84, c.acc) + circ(0, 0, 36, c.bg) + rect(70, -20, 220, 40, c.acc_d) + rect(220, 10, 30, 56, c.acc_d) + rect(262, 10, 28, 40, c.acc_d) + "</g>")


def _books(c: Ink) -> str:
    """A stack of books with an open one on top and a mark in it."""
    out = [_halo(c), shadow(500, 370, c)]
    for x, y, w, h, a, b in ((170, 750, 660, 110, c.main, c.main_d), (220, 640, 590, 110, c.acc, c.acc_d), (190, 540, 600, 100, c.sec, c.sec_d)):
        out.append(rect(x, y, w, h, a, 14) + rect(x + 40, y + 16, w - 40, h - 32, c.paper, 6) + rect(x + 40, y + h * 0.42, w - 40, 5, c.sec_l) + rect(x + 40, y + h * 0.62, w - 40, 5, c.sec_l)
                   + rect(x, y, 60, h, b, 14))
    out.append(path("M500 500C420 430 260 430 170 470V250C260 210 420 210 500 280Z", c.paper) + path("M500 500C580 430 740 430 830 470V250C740 210 580 210 500 280Z", mix(c.paper, c.main, 0.1))
               + path("M150 484V256M850 484V256", stroke=c.main, sw=20) + path("M150 490C260 446 420 450 500 520C580 450 740 446 850 490", stroke=c.main, sw=24)
               + "".join(path(f"M216 {290 + 44 * k}C300 {262 + 44 * k} 390 {268 + 44 * k} 456 {306 + 44 * k}", stroke=c.sec_l, sw=11) for k in range(4))
               + "".join(path(f"M784 {290 + 44 * k}C700 {262 + 44 * k} 610 {268 + 44 * k} 544 {306 + 44 * k}", stroke=c.sec_l, sw=11) for k in range(2))
               + poly([(640, 226), (710, 222), (710, 372), (675, 340), (640, 376)], c.acc))
    return "".join(out)


def _figure(x: float, y: float, s: float, a: str, b: str) -> str:
    """A person as a playing piece: a head and shoulders, no face."""
    return (f'<g transform="translate({x} {y}) scale({s})">' + path("M-120 300V130Q-120 0 0 0T120 130V300Z", a) + path("M20 0Q120 10 120 130V300H40Q70 120 20 0Z", b, extra='fill-opacity="0.45"')
            + circ(0, -92, 78, a) + path("M10 -169A78 78 0 0 1 10 -15A110 110 0 0 0 10 -169Z", b, extra='fill-opacity="0.45"') + "</g>")


def _table(c: Ink) -> str:
    """Three people at a meeting table, a sheet between them."""
    return (_halo(c, 410) + shadow(500, 440, c) + _figure(500, 400, 0.92, c.sec, c.sec_d) + _figure(215, 440, 1.0, c.acc, c.acc_d) + _figure(785, 440, 1.0, c.main_l, c.main)
            + rect(50, 640, 900, 66, c.main, 28) + rect(50, 640, 900, 26, c.main_l, 13) + path("M200 706L150 860M800 706L850 860", stroke=c.main_d, sw=36)
            + poly([(408, 640), (602, 640), (640, 578), (460, 578)], c.paper) + path("M484 594H612M472 614H600", stroke=c.sec_l, sw=9)
            + rect(690, 566, 72, 74, c.paper, 12) + path("M762 582q36 0 36 24t-36 22", stroke=c.paper, sw=12) + rect(690, 592, 72, 16, c.acc))


def _people(c: Ink) -> str:
    """Three people: a few, chosen."""
    return (_halo(c, 410) + shadow(500, 400, c) + _figure(240, 470, 1.3, c.sec, c.sec_d) + _figure(760, 470, 1.3, c.sec, c.sec_d) + _figure(500, 380, 1.6, c.acc, c.acc_d)
            + circ(640, 700, 74, c.main) + path("M606 702l24 24 44-50", stroke=c.paper, sw=17))


def _safe(c: Ink) -> str:
    """A safe with its door half open and folders in it: stored away."""
    return (_halo(c) + shadow(500, 400, c) + rect(170, 800, 90, 60, c.main_d, 10) + rect(600, 800, 90, 60, c.main_d, 10) + rect(120, 180, 620, 640, c.main, 34) + rect(166, 226, 528, 548, c.main_d, 18)
            + "".join(rect(196 + 74 * k, 380 - 22 * (k % 2), 62, 180 + 22 * (k % 2), a, 8) + rect(208 + 74 * k, 410, 38, 44, c.paper, 6) for k, a in enumerate((c.acc, c.sec_l, c.acc_l, c.sec, c.acc, c.sec_l)))
            + rect(166, 560, 528, 22, c.main_l) + rect(210, 650, 300, 110, c.sec, 10) + rect(210, 650, 300, 30, c.sec_l, 10) + rect(320, 700, 80, 20, c.main_d, 10)
            + poly([(740, 190), (910, 120), (910, 880), (740, 810)], c.main_l) + poly([(768, 230), (882, 184), (882, 816), (768, 770)], c.sec) + ell(826, 460, 34, 60, c.paper) + ell(826, 460, 14, 26, c.acc)
            + path("M826 400V520M800 440L852 480", stroke=c.main_d, sw=9) + rect(790, 590, 74, 26, c.acc, 12))


def _restore(c: Ink) -> str:
    """A file that comes back: a sheet inside an arrow that turns round."""
    return (_halo(c) + path("M786 330A350 350 0 1 0 846 560", stroke=c.acc, sw=62) + poly([(690, 372), (880, 372), (850, 180)], c.acc)
            + rect(352, 268, 330, 420, c.main_d, 20, 'fill-opacity="0.2"') + path("M340 252H560L660 352V672H340Z", c.paper) + poly([(560, 252), (660, 352), (560, 352)], c.sec_l)
            + rect(384, 392, 220, 22, c.main, 11) + "".join(rect(384, 448 + 48 * k, w, 16, c.sec_l, 8) for k, w in enumerate((230, 190, 214))) + circ(640, 660, 62, c.main) + path("M612 662l20 20 36-42", stroke=c.paper, sw=14))


def _task(c: Ink) -> str:
    """A task card with a name plate and a day marked for it, pinned to a board."""
    return (_halo(c) + shadow(500, 380, c) + rect(110, 170, 780, 640, c.sec, 24) + rect(138, 198, 724, 584, c.sec_l, 12) + rect(230, 810, 40, 50, c.sec_d) + rect(730, 810, 40, 50, c.sec_d)
            + '<g transform="rotate(-3 420 480)">' + rect(196, 268, 420, 430, c.main_d, 16, 'fill-opacity="0.22"') + rect(184, 252, 420, 430, c.paper, 16) + rect(184, 252, 420, 74, c.main, 16)
            + circ(262, 414, 46, c.acc) + circ(262, 401, 16, c.paper) + path("M232 440a30 26 0 0 1 60 0Z", c.paper) + rect(330, 392, 210, 18, c.main, 9) + rect(330, 424, 140, 14, c.sec_l, 7)
            + "".join(rect(226, 510 + 52 * k, w, 16, c.sec_l, 8) for k, w in enumerate((330, 280, 310))) + circ(394, 252, 24, c.acc) + circ(388, 245, 8, c.acc_l) + "</g>"
            + '<g transform="rotate(5 720 540)">' + rect(640, 392, 190, 220, c.paper, 14) + rect(640, 392, 190, 56, c.acc, 14)
            + "".join(circ(676 + 40 * (k % 4), 480 + 40 * (k // 4), 10, c.acc if k == 6 else c.sec_l) for k in range(12)) + circ(756, 520, 22, "none", f'stroke="{c.acc}" stroke-width="7"') + "</g>")


def _lamp(c: Ink) -> str:
    """A bedside lamp turned low."""
    return (_halo(c) + poly([(330, 460), (670, 460), (860, 860), (140, 860)], c.acc_l, 'fill-opacity="0.4"') + shadow(500, 330, c)
            + poly([(390, 150), (610, 150), (720, 460), (280, 460)], c.acc) + poly([(530, 150), (610, 150), (720, 460), (580, 460)], c.acc_d, 'fill-opacity="0.55"') + ell(500, 460, 220, 26, c.acc_l)
            + rect(484, 470, 32, 160, c.main_d) + path("M430 620Q500 580 570 620Q640 720 590 800H410Q360 720 430 620Z", c.main) + path("M520 600Q560 610 570 620Q640 720 590 800H520Q580 700 520 600Z", c.main_d, extra='fill-opacity="0.5"')
            + rect(360, 790, 280, 40, c.main_l, 14) + rect(120, 828, 760, 34, c.sec, 10) + path("M610 470V560", stroke=c.main_d, sw=7) + circ(610, 574, 14, c.acc))


def _bookmark(c: Ink) -> str:
    """A bookmark: keep it."""
    return (_halo(c, 400) + shadow(500, 260, c) + path("M280 150Q280 100 330 100H670Q720 100 720 150V850L500 690 280 850Z", c.acc)
            + path("M500 100H670Q720 100 720 150V850L500 690Z", c.acc_d, extra='fill-opacity="0.5"') + rect(330, 100, 40, 660, c.acc_l, 0, 'fill-opacity="0.45"')
            + path("M392 400l78 80 150-168", stroke=c.paper, sw=50))


def _warning(c: Ink) -> str:
    """A road sign that warns: what this scene shows goes wrong."""
    tri = "M500 190L826 754H174Z"
    return (_halo(c, 400) + shadow(500, 330, c) + path(tri, c.acc, c.acc, 96) + path("M500 142A48 48 0 0 1 541.6 166L867.6 730A48 48 0 0 1 826 802H500Z", c.acc_d, extra='fill-opacity="0.45"')
            + path("M500 262L752 706H248Z", "none", c.paper, 20) + path("M500 420V560", stroke=c.paper, sw=64) + circ(500, 650, 36, c.paper))


def _send(c: Ink) -> str:
    """A paper plane on its way: pass it on."""
    return (_halo(c, 410) + path("M60 800C200 860 330 800 330 690S200 560 170 660 300 780 420 640", stroke=c.sec, sw=15, extra='stroke-dasharray="4 36"')
            + poly([(930, 150), (300, 470), (470, 560)], c.main) + poly([(930, 150), (470, 560), (500, 800)], c.main_d) + poly([(930, 150), (500, 800), (590, 640)], c.main_l)
            + poly([(930, 150), (590, 640), (780, 730)], c.acc) + poly([(930, 150), (690, 687), (780, 730)], c.acc_d, 'fill-opacity="0.5"'))


SCENES: dict[str, Callable[[Ink], str]] = {
    **{k: v for k, v in ill.SCENES.items() if k not in ill.DIAGRAMS},
    "window": _window, "tap": _tap, "contract": _contract, "drives": _drives, "night": _night, "phone": _phone, "clock": _clock, "lock": _lock, "books": _books,
    "table": _table, "people": _people, "safe": _safe, "restore": _restore, "task": _task, "lamp": _lamp, "bookmark": _bookmark, "send": _send, "warning": _warning}

# a scene's own words -> its object, most specific first; what stands here goes before the lists of ``illustration``
_WORDS: tuple[tuple[str, str], ...] = (
    (r"\btaps?\b|\bwater\b|plumb|\bleaks?\b|नल", "tap"), (r"\bwindows?\b|day ?light|by day\b|sun ?light|\bdamp\b|खिड़क", "window"),
    (r"\bcontracts?\b|\bsign(ed|ing)?\b(?! up)|agreement|paperwork|\blease\b|अनुबंध|दस्तावेज़", "contract"), (r"passwords?|\block(s|ed)?\b|two.factor|log ?in|पासवर्ड", "lock"),
    (r"\brestor\w+|bring .{0,20}\bback\b|\bthe return\b|get .{0,20}\bback\b", "restore"),
    (r"back.?ups?|second copy|\bcop(y|ies)\b|\bdrives?\b|\bservers?\b|बैकअप", "drives"), (r"stor(e|ed|ing) (it|them|this|the \w+|your \w+)( \w+)? ?(away|safely)?|keep .{0,20}\bsafe\b|\barchiv", "safe"),
    (r"\bphone\b|\bquiet (half |quarter )?(of an )?(hour|minute|time)|\bscreens?\b|notification|फ़?ोन", "phone"), (r"(dim|bright|low) (the )?light|\blamp\b|रोशनी", "lamp"),
    (r"one time\b|same (hour|time)|\bhours?\b|\bminutes?\b|get up|wake|alarm|on time|समय|मिनट", "clock"), (r"\bsleep|\bbed(time)?\b|\bnight\b|evening|नींद|रात", "night"),
    (r"every month|each month|every week|each week|\bthe week\b|after a (day|week)|\bdaily\b|with gaps|महीने|हफ़?्ते", "calendar"),
    (r"a name\b|a person\b|\bresponsib|\bowner\b|who does", "task"), (r"\binvit\w+|\b(only|few|fewer|right|which) people\b|\bcolleagues?\b|\bwho decide", "people"), (r"\bmeetings?\b|\bteams?\b|\bagenda\b|बैठक", "table"),
    (r"\bjournals?\b|\bdiar(y|ies)\b|\bnotebooks?\b|डायरी", "checklist"),
    (r"one question|\bask\b|\bquestions?\b|decid|सवाल|पूछ", "chat"), (r"\btest yourself\b|\bstud(y|ies)\b|revis|\bexam|\bbooks?\b|\bread(ing)?\b|पढ़|किताब|परीक्षा", "books"),
    (r"\brisks?\b|\bprotect\w*|\bloss(es)?\b|जोखिम|नुकसान", "shield"), (r"automat|by itself|on its own", "gears"), (r"\blist\b|सूची", "checklist"))
_OWN = tuple((re.compile(p, re.I), s) for p, s in _WORDS)
# a scene that tells what goes wrong never shows a tick, whatever its name says
_WRONG = re.compile(r"\b(mov|push|drag|widen|shift|remov|cancel|delet|ignor|skip)(e|es|ing)?\b.{0,24}\b(stop|limit|rule|plan|check|backup|warning)s?\b.{0,60}\b(rais|increas|add|cost|los|risk|beyond|wors)\w*"
                    r"|\b(rais|increas)\w+ the risk\b|\b(common|costly|classic|biggest) mistakes?\b|\bgoes wrong\b", re.I)
_CLOSING = {"save": "bookmark", "share": "send"}
_TRADE = {"goods": ("shop", "shrinking_basket", "baskets", "one_basket"), "table": ("loaf", "oven", "bowl", "starter", "plate"), "lanes": ("dumbbell", "mat"), "city": ("home_key",),
          "markets": ("leaky_tank", "jar", "shrinking_basket", "boat", "steady", "baskets", "one_basket", "umbrella", "growth"), "shelter": ("umbrella",)}  # pictures of money or of a trade
_CATEGORY = {"care": ("heart", "calendar", "plate", "mat"), "city": ("home_key", "contract", "window", "checklist"), "shelves": ("books", "bulb", "calendar", "target"),
             "grid": ("laptop", "circuit", "gears", "shield"), "table": ("plate", "bowl", "oven", "loaf"), "goods": ("shop", "baskets", "megaphone", "calendar"),
             "lanes": ("dumbbell", "mat", "target", "stairs"), "hills": ("globe", "compass", "signpost", "summit"), "shelter": ("umbrella", "shield", "contract", "home_key"),
             "markets": ("target", "scale", "checklist", "magnifier"), "open": ("compass", "bulb", "target", "signpost")}


def for_piece(texts: list[tuple[str, str]], topic: str, family: str) -> list[str]:
    """One object per scene. ``texts``: (its name, what it says); the name decides first. What a scene names comes before
    everything, also a second time in a piece, but never in two scenes in a row; a scene that names nothing that can be
    drawn gets a neutral object of its category: a wrong picture is worse than a plain one."""
    own = _CATEGORY.get(family, _CATEGORY["open"])
    n = len(texts)
    out: dict[int, str] = {}
    order = tuple(dict.fromkeys((n - 1, *range(1, n - 1), 0)))  # the last line and the points name things; the cover takes its subject once they have theirs
    for i in order:
        name, says = texts[i]
        if 0 < i < n - 1 and _WRONG.search(says) and "warning" not in out.values():
            out[i] = "warning"
            continue
        about = _all(says, family) if 0 < i < n - 1 else _all(topic, family)[:1] if i == 0 else []
        if got := next((x for x in (*_all(name, family), *about) if x not in (out.get(i - 1), out.get(i + 1))), ""):
            out[i] = got
    for i in (x for x in order if x not in out):
        plain = [x for x in (*own, *ill.NEUTRAL) if x not in (out.get(i - 1), out.get(i + 1))]
        out[i] = next((x for x in plain if x not in out.values()), plain[0])
    return [out[i] for i in range(n)]


def _all(text: str, family: str) -> list[str]:
    """What a text names. The wide lists of ``illustration`` come after the own ones, and a trade's own things (a shop, a
    loaf, weights) only in that trade: "store it away" is no shop."""
    more = ill.match_scene(text)
    homes = [k for k, v in _TRADE.items() if more in v] or [family]
    return [*(s for rx, s in _OWN if rx.search(text)), *([more] if more in SCENES and family in homes else [])]


def closing(cta: str) -> str:
    """The object of the last card: what the viewer is asked to do."""
    return _CLOSING["share" if re.search(r"\b(send|share|pass)\b|भेज|साझा", cta, re.I) else "save"]


def second(says: str, first: str, beside: str) -> str:
    """The object of a scene's explanation: another one when the sentence plainly speaks of another thing ("store it
    away" after "a second copy"), else "" and the first one is looked at from closer."""
    got = next((s for rx, s in _OWN if rx.search(says)), "")
    return got if got not in ("", first, beside) else ""


@dataclass(frozen=True)
class Place:
    """Where the object stands: the middle of its drawing, the line it stands on, the side of its drawing and its upper
    edge, in px of the page."""
    x: float
    ground: float
    size: float
    top: float


# the part of its square that a drawing really fills (left, top, right, bottom; measured on the drawn objects)
BOXES: dict[str, tuple[float, float, float, float]] = {
    "baskets": (0.15, 0.29, 0.85, 0.86), "boat": (0.09, 0.05, 0.94, 0.95), "bookmark": (0.28, 0.1, 0.72, 0.85), "books": (0.14, 0.22, 0.86, 0.86),
    "bowl": (0.1, 0.1, 0.91, 0.86), "bulb": (0.06, 0.02, 0.94, 0.93), "calendar": (0.18, 0.18, 0.91, 0.85), "chat": (0.11, 0.2, 0.89, 0.86),
    "checklist": (0.22, 0.1, 0.93, 0.86), "circuit": (0.08, 0.11, 0.92, 0.87), "clock": (0.18, 0.1, 0.82, 0.88), "compass": (0.16, 0.1, 0.84, 0.83),
    "contract": (0.21, 0.09, 0.85, 0.88), "drives": (0.07, 0.09, 0.91, 0.84), "dumbbell": (0.1, 0.5, 0.9, 0.86), "gears": (0.15, 0.18, 0.87, 0.86),
    "globe": (0.08, 0.16, 0.92, 0.85), "growth": (0.08, 0.1, 0.96, 0.86), "heart": (0.04, 0.22, 0.95, 0.8), "home_key": (0.03, 0.32, 0.94, 0.89),
    "hourglass": (0.28, 0.15, 0.72, 0.89), "jar": (0.2, 0.22, 0.8, 0.86), "lamp": (0.12, 0.15, 0.88, 0.86), "laptop": (0.09, 0.26, 0.97, 0.83),
    "leaky_tank": (0.09, 0.33, 0.93, 0.93), "loaf": (0.13, 0.32, 0.89, 0.86), "lock": (0.21, 0.14, 0.94, 0.92), "magnifier": (0.17, 0.19, 0.92, 0.84),
    "mat": (0.12, 0.21, 0.9, 0.86), "megaphone": (0.09, 0.13, 0.95, 0.78), "night": (0.07, 0.07, 0.93, 0.87), "one_basket": (0.12, 0.3, 0.89, 0.88),
    "oven": (0.19, 0.2, 0.81, 0.86), "people": (0.08, 0.1, 0.92, 0.86), "phone": (0.09, 0.04, 0.91, 0.86), "plate": (0.07, 0.21, 0.93, 0.83),
    "restore": (0.12, 0.14, 0.88, 0.91), "safe": (0.12, 0.12, 0.91, 0.88), "scale": (0.03, 0.25, 0.97, 0.86), "send": (0.05, 0.15, 0.93, 0.83),
    "shield": (0.06, 0.11, 0.93, 0.86), "shop": (0.15, 0.24, 0.9, 0.86), "shrinking_basket": (0.02, 0.5, 0.99, 0.86), "signpost": (0.18, 0.13, 0.83, 0.92),
    "stairs": (0.09, 0.11, 0.97, 0.86), "starter": (0.28, 0.2, 0.72, 0.87), "steady": (0.13, 0.33, 0.87, 0.86), "summit": (0.12, 0.06, 1.08, 0.86),
    "table": (0.05, 0.24, 0.95, 0.88), "tap": (0.11, 0.12, 0.89, 0.86), "target": (0.15, 0.1, 0.92, 0.88), "task": (0.11, 0.17, 0.89, 0.86),
    "umbrella": (0.02, 0.03, 0.99, 0.86), "warning": (0.12, 0.13, 0.88, 0.86), "window": (0.1, 0.06, 0.91, 0.88)}
# the right edge of what must stay whole when the camera goes closer, for drawings that say what they are before their end
FOCUS = {"window": 0.78, "tap": 0.76, "circuit": 0.74, "boat": 0.8, "summit": 0.8, "shield": 0.8, "globe": 0.8}
NEAR = 1.5  # how much closer the second look goes, as far as what matters in the drawing stays whole


def fit(name: str, left: float, right: float, top: float, bottom: float, *, page_h: float, near: bool = False) -> Place:
    """The object as large as the free part of the page lets it be, standing on ``bottom``. ``near``: larger, from
    ``top`` down to the very edge of the page; it may run out at the right, never through its feet or the part that says
    what it is."""
    x0, y0, x1, y1 = BOXES[name]
    size = min((right - left) / (x1 - x0), (bottom - top) / (y1 - y0))
    if near:
        a1 = FOCUS.get(name, x1)
        big = min(size * NEAR, (right - left) / (a1 - x0), (page_h - 20 - top) / (y1 - y0))
        if big > size * 1.08:  # it starts where the whole one would: what runs out of the page runs out at the right
            return Place((left + right) / 2 - ((x0 + a1) / 2 - 0.5) * big, top + (G / 1000 - y0) * big, big, top)
    ground = bottom - (y1 - G / 1000) * size
    return Place((left + right) / 2 - ((x0 + x1) / 2 - 0.5) * size, ground, size, ground - (G / 1000 - y0) * size)


def svg(name: str, palette: Palette, w: int, h: int, p: Place, *, field: str) -> str:
    """The object in its place on a ``w`` x ``h`` page, on a disc of the accent that is only a breath of colour."""
    c = ink_for(palette)
    hot = palette.accent
    c = replace(c, back=mix(field, hot, 0.13), ground=mix(field, "#000000", 0.2))
    k = p.size / 1000
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" aria-hidden="true" data-object="{name}" '
            f'style="position:absolute;inset:0"><g transform="translate({p.x - p.size / 2:.1f} {p.ground - G * k:.1f}) scale({k:.4f})">{SCENES[name](c)}</g></svg>')


__all__ = ["Place", "SCENES", "closing", "fit", "for_piece", "second", "svg"]
