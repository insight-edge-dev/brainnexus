"""Do the style sheets of a page hide a piece of its text? (Mission 46, T048, CA44-C121; PROPOSED, sandbox). Pure: nothing is fetched or run.

Asked for one thing only: whether the registered notice of a page is seen by a visitor (``core.guardian.page_content``). The parts of the
page that hold the notice are followed from the text up to the root, on a phone and on a wide screen, in light and in dark, with the
rules of the page's own style sheets: not shown, no size, moved off the screen, text in the colour of its background. The answer is
``visible``, ``hidden`` or ``unknown``. What this reader does not understand and what could hide the text is ``unknown``, never visible.
Not looked at: a part that lies on top of another one, and what a script changes later.
"""

from __future__ import annotations

import colorsys
import hashlib
import re
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from PIL.ImageColor import colormap

VISIBLE, HIDDEN, UNKNOWN = "visible", "hidden", "unknown"
MAX_CSS, MAX_RULES, MAX_CHAIN, MAX_OTHERS = 2 * 1024 * 1024, 40_000, 150, 80
SCREENS = tuple((width, dark) for width in (390, 1280) for dark in (False, True))
OFF = 500.0  # px outside the screen
FEW = 2.0  # px: a box that small shows no words


class Node(NamedTuple):
    parent: int  # -1: the root
    tag: str
    attrs: dict[str, str]


@dataclass(frozen=True)
class Compound:
    tag: str | None = None
    ids: tuple[str, ...] = ()
    classes: tuple[str, ...] = ()
    attrs: tuple[tuple[str, str, str], ...] = ()


@dataclass(frozen=True)
class Rule:
    parts: tuple[tuple[str, Compound], ...]  # from left to right: how it is joined to the part before it, and the part
    spec: tuple[int, int, int]
    order: int
    layer: int
    media: tuple[str, ...]
    sure: bool  # False: a part of the selector or of its condition was not understood; it may or may not count
    said: tuple[tuple[str, str, bool], ...]


@dataclass
class Sheet:
    """Every rule of the page that could matter, by the last part of its selector."""

    rules: dict[str, list[Rule]] = field(default_factory=lambda: defaultdict(list))
    moves: set[str] = field(default_factory=set)  # animations that change whether something is seen
    hiding_moves: set[str] = field(default_factory=set)  # those that hide it later than at their start
    layers: dict[str, int] = field(default_factory=dict)
    n: int = 0
    unread: str | None = None  # why a style sheet could not be read
    digest: str = ""  # of every rule that was read


_BOX = ("top", "right", "bottom", "left")
_ASKED = frozenset({"display", "visibility", "opacity", "font-size", "width", "height", "max-width", "max-height", "overflow-x", "overflow-y", "position",
                    *_BOX, "text-indent", "margin-left", "margin-top", "transform", "translate", "scale", "zoom", "clip", "clip-path", "color",
                    "-webkit-text-fill-color", "background-color", "background-image", "animation-name", "content-visibility", "filter"})
_SEEN_OR_NOT = frozenset({"display", "visibility", "content-visibility", "opacity", "clip-path", "font-size", "color"})
_INHERITED = frozenset({"visibility", "color", "-webkit-text-fill-color", "font-size", "text-indent"})
_AT_REST_NEVER = frozenset({"hover", "active", "focus", "focus-visible", "focus-within", "visited", "target", "checked", "indeterminate", "disabled", "invalid",
                            "user-invalid", "placeholder-shown", "popover-open", "modal", "fullscreen", "autofill", "-webkit-autofill", "host", "host-context",
                            "before", "after", "first-line", "first-letter", "playing", "picture-in-picture"})
_TRUE_HERE = frozenset({"link", "any-link", "enabled", "defined"})
_TOKEN = re.compile(r"\\.|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|url\([^)\"']*\)|[{};]", re.DOTALL)
_IDENT = r"(?:[-\w\u0080-\uffff]|\\[0-9a-fA-F]{1,6}\s?|\\.)+"
_PIECE = re.compile(rf"#(?P<id>{_IDENT})|\.(?P<cls>{_IDENT})|\[(?P<attr>[^\]]*)\]|(?P<pseudo>::?)(?P<name>[-\w]+)(?P<open>\()?|(?P<tag>{_IDENT}|\*)|(?P<amp>&)", re.DOTALL)
_IMPORT = re.compile(r"@import\s+(?:url\(\s*)?[\"']?([^\"')\s;]+)[\"']?\s*\)?([^;{}]*)", re.IGNORECASE)
_ATTR = re.compile(r"\s*([-\w:]+)\s*(?:([~|^$*]?=)\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s\"']+))\s*[iIsS]?\s*)?$")
_LENGTH = re.compile(r"([+-]?(?:\d+\.?\d*|\.\d+))(px|pt|pc|em|rem|ex|ch|%|vw|vh|vmin|vmax|in|cm|mm|svh|dvh|lvh)?$")
_PX = {"px": 1.0, "pt": 4 / 3, "pc": 16.0, "in": 96.0, "cm": 37.8, "mm": 3.78, "rem": 16.0, "ex": 8.0, "ch": 8.0}
_SIZES = {"xx-small": 9.0, "x-small": 10.0, "small": 13.0, "medium": 16.0, "large": 18.0, "x-large": 24.0, "xx-large": 32.0, "xxx-large": 48.0}


def _text(ident: str) -> str:
    return re.sub(r"\\([0-9a-fA-F]{1,6})\s?|\\(.)", lambda m: chr(min(int(m[1], 16), 0xFFFF)) if m[1] else m[2], ident, flags=re.DOTALL)


def _split(s: str, sign: str = ",") -> list[str]:
    """Split at a sign that stands outside brackets."""
    out, deep, at = [], 0, 0
    for i, ch in enumerate(s):
        if ch in "([":
            deep += 1
        elif ch in ")]":
            deep = max(0, deep - 1)
        elif deep == 0 and (ch == sign or sign == " " and ch.isspace()):
            out.append(s[at:i])
            at = i + 1
    return [x.strip() for x in [*out, s[at:]] if x.strip()]


# ---- reading the rules -----------------------------------------------------------------------------------------------------
def _selector(s: str) -> tuple[tuple[tuple[str, Compound], ...], tuple[int, int, int], bool] | None:
    """The parts of one selector. ``None``: it never counts for a page at rest, for example ``:hover`` or ``::before``."""
    parts: list[tuple[str, Compound]] = []
    sure, spec = True, [0, 0, 0]
    joined, i, n = "", 0, len(s)
    tag: str | None = None
    ids: list[str] = []
    classes: list[str] = []
    attrs: list[tuple[str, str, str]] = []
    empty = True

    def close() -> None:
        nonlocal tag, empty, ids, classes, attrs
        parts.append((joined, Compound(tag, tuple(ids), tuple(classes), tuple(attrs))))
        tag, ids, classes, attrs, empty = None, [], [], [], True

    while i < n:
        if s[i].isspace() or s[i] in ">+~":
            j = i
            while j < n and (s[j].isspace() or s[j] in ">+~"):
                j += 1
            sign = s[i:j].strip()
            if j == n:
                break
            if not empty:
                if sign in ("+", "~"):  # a part beside this one: only that part's own surroundings are kept
                    sure = False
                    tag, ids, classes, attrs, empty = None, [], [], [], True
                else:
                    close()
                    joined = ">" if sign == ">" else " " if not sign else "?"
                    sure = sure and joined != "?"
            i = j
            continue
        m = _PIECE.match(s, i)
        if m is None:
            return (tuple(parts), (9, 0, 0), False) if parts else ((("", Compound()),), (9, 0, 0), False)
        i = m.end()
        empty = False
        if m["id"]:
            ids.append(_text(m["id"]))
            spec[0] += 1
        elif m["cls"]:
            classes.append(_text(m["cls"]))
            spec[1] += 1
        elif m["attr"] is not None:
            a = _ATTR.match(m["attr"])
            spec[1] += 1
            if a is None:
                sure = False
            else:
                attrs.append((a[1].lower(), a[2] or "", next((x for x in a.groups()[2:] if x is not None), "")))
        elif m["pseudo"]:
            name, inner = m["name"].lower(), ""
            if m["open"]:
                deep, j = 1, i
                while j < n and deep:
                    deep += {"(": 1, ")": -1}.get(s[j], 0)
                    j += 1
                inner, i = s[i:j - 1], j
            if m["pseudo"] == "::" or name in _AT_REST_NEVER:
                return None
            if name == "root":
                tag = "html"
            elif name not in _TRUE_HERE:
                sure = False
            spec[1] += 0 if name == "where" else 1
            if name in ("is", "not", "has") and "#" in inner:
                spec[0] += 1
        elif m["tag"]:
            if m["tag"] != "*":
                tag = _text(m["tag"]).lower()
                spec[2] += 1
        else:
            sure = False
    if not empty:
        close()
    if not parts:
        return ((("", Compound()),), (9, 0, 0), False)
    if len(parts) > 12:
        parts, sure = parts[-12:], False
    return tuple(parts), (spec[0], spec[1], spec[2]), sure


def _long(prop: str, value: str) -> list[tuple[str, str]]:
    """A short form says several things at once. What it says is read later, when the values behind ``var(…)`` are known."""
    if prop == "background":
        return [("background-color", f"@background {value}"), ("background-image", f"@background {value}")]
    if prop == "font":
        return [("font-size", f"@font {value}")]
    if prop == "overflow":
        v = value.split()
        return [("overflow-x", v[0]), ("overflow-y", v[-1])] if v else []
    if prop in ("inset", "margin"):
        return [(side if prop == "inset" else f"margin-{side}", f"@{i} {value}") for i, side in enumerate(_BOX) if prop == "inset" or side in ("left", "top")]
    if prop in ("animation", "-webkit-animation", "-webkit-animation-name"):
        return [("animation-name", value)]
    if prop in ("inset-inline-start", "inset-inline-end", "inset-block-start", "inset-block-end"):
        return [({"inline-start": "left", "inline-end": "right", "block-start": "top", "block-end": "bottom"}[prop[6:]], value)]
    if prop == "margin-inline-start":
        return [("margin-left", value)]
    if prop in ("-webkit-transform", "-webkit-clip-path", "-webkit-filter"):
        return [(prop[8:], value)]
    return [(prop, value)] if prop in _ASKED or prop.startswith("--") else []


def declarations(css: str) -> list[tuple[str, str, bool]]:
    out = []
    for one in _split(css, ";"):
        name, sep, value = one.partition(":")
        if not sep:
            continue
        name, value = name.strip(), value.strip()
        strong = re.search(r"!\s*important\s*$", value, re.IGNORECASE)
        value = value[:strong.start()].strip() if strong else value
        if not name.startswith("--"):
            name, value = name.lower(), value.lower()
        out += [(p, v[:2000], strong is not None) for p, v in _long(name, value) if v]
    return out


def _clean(css: str) -> str:
    return re.sub(r"/\*.*?(?:\*/|\Z)", " ", css.replace("\x00", ""), flags=re.DOTALL)


def imports(css: str) -> list[tuple[str, str]]:
    """The style sheets this one takes in, as they are written, and under which condition."""
    return [(m[1], m[2].strip()) for m in _IMPORT.finditer(_clean(css))]


def add(sheet: Sheet, css: str, media: str = "") -> None:
    """Take in the rules of one style sheet. What it takes in itself (``imports``) is the caller's."""
    css = _clean(css)
    sheet.digest = hashlib.sha256(f"{sheet.digest}|{media}|{css}".encode()).hexdigest()
    top = {"kind": "rules", "media": (media,) if media.strip() else (), "sure": True, "layer": None, "sel": None, "said": []}
    stack, at = [top], 0

    def layer(name: str) -> int:
        return sheet.layers.setdefault(name, len(sheet.layers))

    def end(ctx: dict[str, Any]) -> None:
        if ctx["kind"] == "frame":
            said = [(p, v) for p, v, _ in ctx["said"] if p in _SEEN_OR_NOT or p == "transform" and re.search("translate|scale|matrix|3d", v)]
            if said:
                sheet.moves.add(ctx["name"])
            if not ctx["start"] and any(p != "opacity" or not v.strip("0%.") for p, v in said):
                sheet.hiding_moves.add(ctx["name"])
        if ctx["kind"] != "style" or not ctx["said"]:
            return
        for sel in ctx["sel"]:
            if sheet.n >= MAX_RULES:
                sheet.unread = "the page has too many style rules"
                return
            if (got := _selector(sel)) is None:
                continue
            parts, spec, sure = got
            last = parts[-1][1]
            key = f"#{last.ids[0]}" if last.ids else f".{last.classes[0]}" if last.classes else last.tag or "*"
            sheet.n += 1
            sheet.rules[key].append(Rule(parts, spec, sheet.n, 10**6 if ctx["layer"] is None else ctx["layer"], ctx["media"], sure and ctx["sure"], tuple(ctx["said"])))

    def statement(s: str) -> None:
        s, ctx = s.strip(), stack[-1]
        if not s:
            return
        if ctx["kind"] in ("style", "frame"):
            ctx["said"] += declarations(s)
        elif s.lower().startswith("@layer"):
            for name in _split(s[6:]):
                layer(name)

    for m in _TOKEN.finditer(css):
        ch = m[0]
        if ch not in "{};":
            continue
        said = css[at:m.start()]
        at = m.end()
        if ch == ";":
            statement(said)
        elif ch == "}":
            statement(said)
            if len(stack) > 1:
                end(stack.pop())
        else:
            ctx, head = stack[-1], " ".join(said.split())
            new = {**ctx, "said": []}
            low = head.lower()
            if ctx["kind"] == "moves":
                new.update(kind="frame", start=low in ("from", "0%"))
            elif ctx["kind"] in ("skip", "frame"):
                new["kind"] = "skip"
            elif low.startswith("@media"):
                new["media"] = (*ctx["media"], head[6:])
            elif low.startswith("@layer"):
                new["layer"] = layer(head[6:].strip() or f"nameless {len(sheet.layers)}")
            elif re.match(r"@(-webkit-|-moz-)?keyframes", low):
                new.update(kind="moves", name=head.split()[-1].strip("\"'").lower())
            elif low.startswith(("@supports", "@container", "@scope", "@starting-style", "@-moz-document")):
                new["sure"] = False
                new["kind"] = "skip" if low.startswith("@starting-style") else ctx["kind"]
            elif low.startswith("@"):
                new["kind"] = "skip"
            else:
                sels = _split(head)[:500]
                if ctx["sel"] is not None:  # a rule inside a rule
                    sels = [c.replace("&", p) if "&" in c else f"{p} {c}" for p in ctx["sel"] for c in sels][:500]
                new.update(kind="style", sel=sels)
            if len(stack) > 60:
                sheet.unread = "a style sheet of the page could not be read"
                return
            if new["kind"] == "style" and ctx["kind"] == "style" and low.startswith("@"):
                new["sel"] = ctx["sel"]
            stack.append(new)
    statement(css[at:])
    while len(stack) > 1:
        end(stack.pop())


# ---- which values count ----------------------------------------------------------------------------------------------------
def _media(q: str, width: int, dark: bool) -> bool | None:
    def one(s: str) -> bool | None:
        s = s.strip().lower()
        if s in ("", "all", "screen", "only screen", "only all"):
            return True
        if s in ("print", "speech", "tv", "only print"):
            return False
        if (m := re.fullmatch(r"\(\s*prefers-color-scheme\s*:\s*(dark|light)\s*\)", s)):
            return dark == (m[1] == "dark")
        if (m := re.fullmatch(r"\(\s*(min|max)-(?:device-)?width\s*:\s*([\d.]+)(px|em|rem)\s*\)", s)):
            px = float(m[2]) * (1 if m[3] == "px" else 16)
            return width >= px if m[1] == "min" else width <= px
        if (m := re.fullmatch(r"\(\s*width\s*(>=|<=|<|>)\s*([\d.]+)(px|em|rem)\s*\)", s)):
            px = float(m[2]) * (1 if m[3] == "px" else 16)
            return {">=": width >= px, "<=": width <= px, "<": width < px, ">": width > px}[m[1]]
        return None

    def every(s: str) -> bool | None:
        s = s.strip()
        if re.match(r"not\b", s, re.IGNORECASE):
            got = every(s[3:])
            return None if got is None else not got
        got = [one(x) for x in re.split(r"\band\b", s, flags=re.IGNORECASE)]
        return False if False in got else None if None in got else True

    try:
        got = [every(x) for x in _split(q)] or [True]
    except ValueError:
        return None
    return True if True in got else None if None in got else False


def _fits(c: Compound, n: Node) -> bool:
    if c.tag is not None and c.tag != n.tag:
        return False
    if c.ids and any(i != n.attrs.get("id") for i in c.ids):
        return False
    if c.classes and not set(c.classes) <= set(n.attrs.get("class", "").split()):
        return False
    for name, how, want in c.attrs:
        has = n.attrs.get(name)
        if has is None or how and not {"=": has == want, "~=": want in has.split(), "^=": bool(want) and has.startswith(want), "$=": bool(want) and has.endswith(want),
                                       "*=": bool(want) and want in has, "|=": has == want or has.startswith(f"{want}-")}[how]:
            return False
    return True


def _matches(r: Rule, chain: Sequence[Node], i: int) -> bool:
    if not _fits(r.parts[-1][1], chain[i]):
        return False
    here = {i}
    for k in range(len(r.parts) - 1, 0, -1):
        joined, before = r.parts[k][0], r.parts[k - 1][1]
        ask: Iterable[int] = (j - 1 for j in here if j) if joined == ">" else range(max(here))
        here = {j for j in ask if _fits(before, chain[j])}
        if not here:
            return False
    return True


def _values(chain: Sequence[Node], sheet: Sheet, width: int, dark: bool) -> list[dict[str, list[str]]]:
    """For every part of the chain and every property: the value that counts, then those that may count instead."""
    out = []
    for i, node in enumerate(chain):
        found: dict[str, list[tuple[Any, str, bool]]] = defaultdict(list)
        keys = {"*", node.tag, f"#{node.attrs.get('id')}", *(f".{c}" for c in node.attrs.get("class", "").split())}
        for r in (r for k in keys for r in sheet.rules.get(k, ()) if _matches(r, chain, i)):
            on = [_media(q, width, dark) for q in r.media]
            if False in on:
                continue
            for k, (prop, value, strong) in enumerate(r.said):
                found[prop].append(((strong, False, -r.layer if strong else r.layer, r.spec, r.order, k), value, r.sure and None not in on))
        for n, (prop, value, strong) in enumerate(declarations(node.attrs.get("style", ""))):
            found[prop].append(((strong, True, 0, (0, 0, 0), 0, n), value, True))
        weak = (False, False, -1, (0, 0, 0), 0, 0)  # what the page says without a style sheet, and what a browser does by itself
        for name, tags, prop in (("bgcolor", None, "background-color"), ("color", ("font",), "color"), ("text", ("body",), "color")):
            if node.attrs.get(name) and (tags is None or node.tag in tags):
                found[prop].append((weak, node.attrs[name].strip().lower(), True))
        if node.tag == "a":
            found["color"].append(((False, False, -2, (0, 0, 0), 0, 0), "#0000ee", True))
        elif node.tag == "mark":
            found["background-color"].append(((False, False, -2, (0, 0, 0), 0, 0), "#ffff00", True))
        said: dict[str, list[str]] = {}
        for prop, xs in found.items():
            xs.sort(key=lambda x: x[0], reverse=True)
            first = next((k for k, x in enumerate(xs) if x[2]), len(xs))
            sure = xs[first][1] if first < len(xs) else ""  # empty: nothing is said for certain
            said[prop] = [sure, *dict.fromkeys(x[1] for x in xs[:first] if x[1] != sure)]
        out.append(said)
    return out


# ---- what a value means ----------------------------------------------------------------------------------------------------
class _Unclear(Exception):
    pass


def _px(v: str, em: float = 16.0) -> tuple[float, bool]:
    """A length in px. ``True``: it depends on the size of the screen or of the part around it; the number is then a rough one."""
    v = v.strip()
    if (m := re.match(r"clamp\(\s*([^,()]+),", v)):
        return _px(m[1], em)
    m = _LENGTH.match(v)
    if m is None:
        raise _Unclear
    n, unit = float(m[1]), m[2]
    if unit is None:
        if n:
            raise _Unclear
        return 0.0, False
    if unit == "em":
        return n * em, False
    return (n * _PX[unit], False) if unit in _PX else (n * 4, n != 0)


def colour(v: str) -> tuple[float, float, float, float]:
    """Red, green, blue (0 to 1) and how solid it is."""
    v = v.strip().lower()
    if v == "transparent":
        return 0, 0, 0, 0
    named = colormap.get(v, v)  # Pillow replaces a name in this table by its three numbers once a picture was drawn with it
    v = named if isinstance(named, str) else "#{:02x}{:02x}{:02x}".format(*named[:3])
    if (m := re.fullmatch(r"#([0-9a-f]{3,8})", v)) and len(m[1]) in (3, 4, 6, 8):
        h = m[1] if len(m[1]) > 4 else "".join(c * 2 for c in m[1])
        r, g, b, a = (int((h + "ff")[i:i + 2], 16) / 255 for i in (0, 2, 4, 6))
        return r, g, b, a
    if (m := re.fullmatch(r"(rgb|hsl)a?\(([^()]*)\)", v)):
        x = [p for p in re.split(r"[\s,/]+", m[2].strip()) if p]
        try:
            a = 1.0 if len(x) < 4 else float(x[3].rstrip("%")) / (100 if x[3].endswith("%") else 1)
            if m[1] == "rgb":
                r, g, b = (min(1.0, max(0.0, float(p.rstrip("%")) / (100 if p.endswith("%") else 255))) for p in x[:3])
            else:
                r, g, b = colorsys.hls_to_rgb(float(x[0].removesuffix("deg")) % 360 / 360, float(x[2].rstrip("%")) / 100, float(x[1].rstrip("%")) / 100)
            return r, g, b, a
        except (ValueError, IndexError):
            raise _Unclear from None
    raise _Unclear


def contrast(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    def light(c: tuple[float, ...]) -> float:
        r, g, x = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in c[:3])
        return 0.2126 * r + 0.7152 * g + 0.0722 * x

    one, two = sorted((light(a), light(b)), reverse=True)
    return (one + 0.05) / (two + 0.05)


def _state(chain: Sequence[Node], said: Callable[[int, str], str], sheet: Sheet) -> str:
    """One situation: every value is known. ``hidden`` counts before ``unknown``."""
    unsure = False

    def raw(i: int, prop: str) -> str:
        v = said(i, prop)
        for _ in range(8):  # the values behind var(…)
            m = re.search(r"var\(\s*(--[-\w]+)\s*(?:,((?:[^()]|\([^()]*\))*))?\)", v)
            if m is None:
                break
            inner = next((x for j in range(i, -1, -1) if (x := said(j, m[1])) and x != "inherit"), None)
            if inner is None:
                inner = m[2]
            if inner is None:
                raise _Unclear
            v = f"{v[:m.start()]}{inner.strip()}{v[m.end():]}"
            if len(v) > 5000:
                raise _Unclear
        if "var(" in v:
            raise _Unclear
        return v if m_custom(prop) else v.lower()

    def m_custom(prop: str) -> bool:
        return prop.startswith("--")

    def get(i: int, prop: str) -> str:
        """What is said here; empty: nothing, or the usual value."""
        v = raw(i, prop)
        if v == "inherit":
            return "" if prop in _INHERITED else get(i - 1, prop) if i else ""
        if v in ("initial", "unset", "revert", "revert-layer"):
            return "initial" if prop in _INHERITED and v == "initial" else ""
        if v.startswith("@background "):
            v = v[12:]
            if prop == "background-image":
                return "image" if re.search(r"url\(|gradient\(|image\(|image-set\(", v) else ""
            colours = []
            for x in _split(v.replace("/", " / "), " "):
                try:
                    colour(x)
                    colours.append(x)
                except _Unclear:
                    if "(" in x and not re.match(r"url\(|[-\w]*gradient\(|[-\w]*image", x):
                        raise
            return colours[-1] if colours else ""
        if v.startswith("@font "):
            size = next((x.split("/")[0] for x in _split(v[6:], " ") if (m := _LENGTH.match(x.split("/")[0])) and (m[2] or float(m[1]) == 0) or x.split("/")[0] in _SIZES), None)
            if size is None:
                raise _Unclear
            return size
        if (m := re.match(r"@([0-3]) (.*)", v)):
            box = _split(m[2], " ")
            return box[min(int(m[1]), len(box) - 1) if len(box) != 3 or m[1] != "3" else 1] if len(box) in (1, 3, 4) else box[int(m[1]) % 2]
        return v

    def check(fn: Callable[[], bool | None]) -> bool:
        """True: hidden. ``None`` and what is not understood make the answer unsure."""
        nonlocal unsure
        try:
            got = fn()
        except (_Unclear, ValueError, IndexError):
            got = None
        if got is None:
            unsure = True
        return got is True

    size = 16.0
    for i, node in enumerate(chain):
        inline = node.tag in ("a", "b", "i", "em", "strong", "span", "small", "font", "u", "sub", "sup", "label", "abbr", "cite")

        def text_size(i: int = i) -> None:
            nonlocal size
            v = get(i, "font-size")
            if v == "initial":
                size = 16.0
            elif v in _SIZES:
                size = _SIZES[v]
            elif v in ("smaller", "larger"):
                size *= 0.83 if v == "smaller" else 1.2
            elif v.endswith("%"):
                size *= float(v[:-1]) / 100
            elif v:
                size, rough = _px(v, size)
                if rough:
                    raise _Unclear

        def moving(moves: set[str], i: int = i) -> bool:
            return any(x in moves for x in re.split(r"[\s,]+", get(i, "animation-name"))) if moves else False

        def shown(i: int = i) -> bool | None:
            if get(i, "display") == "none" or get(i, "content-visibility") == "hidden":
                return True
            v = get(i, "opacity")
            if v and (float(v.rstrip("%")) / (100 if v.endswith("%") else 1)) <= 0.1:
                return None if moving(sheet.moves) else True
            return None if moving(sheet.hiding_moves) else False

        def far(i: int = i) -> bool | None:
            unclear = False
            sides = [get(i, "margin-left"), get(i, "margin-top")]
            if get(i, "position") in ("absolute", "fixed", "relative", "sticky", "-webkit-sticky"):
                sides += [get(i, s) for s in _BOX]
            for v in sides:
                if v in ("", "auto"):
                    continue
                n, rough = _px(v, size)
                if not rough and (n <= -OFF or n >= 5000):
                    return True
                unclear |= rough and (n <= -200 or n >= 400)  # half of what is around it, or more
            return None if unclear else False

        def bent(i: int = i) -> bool | None:
            v = " ".join(x for x in (get(i, "transform"), f"translate({get(i, 'translate').replace(' ', ',')})" if get(i, "translate") not in ("", "none") else "",
                                     f"scale({get(i, 'scale').replace(' ', ',')})" if get(i, "scale") not in ("", "none") else "") if x and x != "none")
            zoom = get(i, "zoom")
            if zoom and zoom not in ("normal", "reset") and float(zoom.rstrip("%")) <= 0.1:
                return True
            unclear = False
            for name, inner in re.findall(r"([\w-]+)\(([^()]*)\)", v):
                xs = [x.strip() for x in inner.split(",")]
                if name.startswith("scale"):
                    if any(abs(float(x.rstrip("%"))) / (100 if x.endswith("%") else 1) <= 0.1 for x in (xs[:2] if name != "scalez" else [])):
                        return True
                elif name.startswith("translate"):
                    for x in xs[:2] if name != "translatez" else []:
                        n, rough = _px(x, size)
                        if not rough and abs(n) >= OFF:
                            return True
                        unclear |= rough and abs(n) > 200
                elif name not in ("rotate", "rotatez", "skew", "skewx", "skewy", "perspective"):
                    unclear = True
            return None if unclear or "(" in re.sub(r"[\w-]+\([^()]*\)", "", v) else False

        def small(i: int = i, inline: bool = inline) -> bool | None:
            if not any(get(i, o) in ("hidden", "clip", "scroll", "auto") for o in ("overflow-x", "overflow-y")):
                return False
            for p in ("width", "height", "max-width", "max-height"):
                v = get(i, p)
                if v in ("", "auto", "none") or re.match(r"(min|max|fit)-content|calc|min\(|max\(|fit-content|-webkit|-moz|stretch", v):
                    continue
                n, _ = _px(v, size)
                if n <= (FEW if "width" in p else 7.0):
                    return None if inline and get(i, "display") == "" and get(i, "position") in ("", "static", "relative") else True
            return False

        def cut(i: int = i) -> bool | None:
            clip, path = get(i, "clip"), get(i, "clip-path")
            if clip not in ("", "auto") and get(i, "position") in ("absolute", "fixed"):
                m = re.fullmatch(r"rect\(([^()]*)\)", clip)
                x = [p for p in re.split(r"[\s,]+", m[1].strip()) if p] if m else []
                if len(x) != 4:
                    return None
                if "auto" not in x:
                    top, right, bottom, left = (_px(p, size)[0] for p in x)
                    if bottom - top <= FEW or right - left <= FEW:
                        return True
                else:
                    return None
            if path in ("", "none"):
                return False
            if (m := re.match(r"(inset|circle)\(\s*([\d.]+)(%|px)?", path)):
                n = float(m[2])
                if m[1] == "inset" and m[3] == "%" and n >= 50 or m[1] == "circle" and n == 0:
                    return True
                if m[1] == "inset" and n == 0:
                    return None if len(path) > 12 else False
            return None

        def filtered(i: int = i) -> bool | None:
            v = get(i, "filter")
            if (m := re.search(r"opacity\(\s*([\d.]+)(%?)", v)):
                return True if float(m[1]) / (100 if m[2] else 1) <= 0.1 else None
            return None if re.search(r"blur|brightness|contrast|url\(", v) else False

        try:
            text_size()
        except (_Unclear, ValueError):
            unsure = True
        if any([check(f) for f in (shown, far, bent, small, cut, filtered)]):
            return HIDDEN

    def nearest(prop: str) -> tuple[int, str]:
        return next(((i, v) for i in range(len(chain) - 1, -1, -1) if (v := get(i, prop))), (-1, ""))

    def drawn() -> bool | None:
        if nearest("visibility")[1] in ("hidden", "collapse"):
            return True
        if size < 4:
            return True
        indent = nearest("text-indent")[1]
        if indent not in ("", "initial"):
            n, rough = _px(indent.split()[0], size)
            if abs(n) >= OFF and not rough:
                return True
            if rough and abs(n) > 200:
                return None
        return None if size < 8 else False

    def coloured() -> bool | None:
        at, ink = nearest("-webkit-text-fill-color")
        if ink in ("", "initial", "currentcolor"):
            at, ink = nearest("color")
        if ink == "currentcolor":
            at, ink = next(((i, v) for i in range(at - 1, -1, -1) if (v := get(i, "color")) and v != "currentcolor"), (-1, ""))
        front = colour("#000" if ink in ("", "initial") else ink)
        if front[3] <= 0.1:
            return None if any(get(i, "background-image") not in ("", "none") for i in range(len(chain))) else True  # letters cut out of a picture
        behind = colour("#fff")
        for i in range(len(chain) - 1, -1, -1):
            if get(i, "background-image") not in ("", "none"):
                return None
            if (v := get(i, "background-color")):
                c = front if v == "currentcolor" else colour(v)
                if c[3] == 0:
                    continue
                if c[3] < 1:
                    return None
                behind = c
                break
        c = contrast(front, behind)
        return True if c <= 1.15 else None if c < 2 or front[3] < 0.5 else False

    if check(drawn) or check(coloured):
        return HIDDEN
    return UNKNOWN if unsure else VISIBLE


def seen(nodes: Sequence[Node], at: int, sheet: Sheet) -> str:
    """Whether a visitor sees the text that stands directly in ``nodes[at]``."""
    way = []
    while at >= 0:
        way.append(nodes[at])
        at = nodes[at].parent
        if len(way) > MAX_CHAIN:
            return UNKNOWN
    chain, states = way[::-1], set()
    for width, dark in SCREENS:
        values = _values(chain, sheet, width, dark)

        def usual(i: int, prop: str, values: list[dict[str, list[str]]] = values) -> str:
            return values[i].get(prop, [""])[0]

        first = _state(chain, usual, sheet)
        others = [(i, p, v) for i, x in enumerate(values) for p, vs in x.items() for v in vs[1:]]
        if len(others) > MAX_OTHERS or any(_state(chain, lambda i, p, o=o, u=usual: o[2] if (i, p) == (o[0], o[1]) else u(i, p), sheet) != first for o in others):
            first = UNKNOWN  # a rule that may or may not count would change the answer
        states.add(first)
    return HIDDEN if HIDDEN in states else UNKNOWN if UNKNOWN in states else VISIBLE


__all__ = ["HIDDEN", "MAX_CSS", "Node", "Sheet", "UNKNOWN", "VISIBLE", "add", "colour", "contrast", "declarations", "imports", "seen"]
