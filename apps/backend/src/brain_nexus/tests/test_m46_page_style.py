"""Mission 46 (T048, CA44-C121): style sheets that hide the registered notice of a page. Every page and every sheet is made up."""

from __future__ import annotations

import time

import pytest
from PIL.ImageColor import getrgb

from brain_nexus.core.guardian import destinations as DE
from brain_nexus.core.guardian import page_content as PC
from brain_nexus.core.guardian import page_style as PS
from brain_nexus.tests.test_m45_guardian_unit import Page, public
from brain_nexus.tests.test_m46_page_content_unit import NOTICE, NOW, URL, got, known, page

BOX = '<main class="wrap"><footer id="foot" class="small dim"><p class="note" data-kind="legal">{}</p></footer></main>'.format(NOTICE)


def found(css: str = "", box: str = BOX, head: str = "", sheets: dict[str, str | None] | None = None) -> str:
    p = PC.read(URL, page(head=f'<meta name="viewport" content="x">{head}<style>{css}</style>', notice=box))
    p.style = PC.style_of(p, lambda u: (sheets or {}).get(u))
    return PC.facts(URL, p, NOTICE)["notice"]["found"]


@pytest.mark.parametrize("css", [
    ".note{display:none}", "#foot{display:none}", ".wrap p{display:none}", "main > footer{DISPLAY : NONE !important}", "[data-kind=legal]{display:none}", "p[data-kind^='leg']{display:none}",
    ".x,.note{visibility:hidden}", "footer{visibility:collapse}", ".note{opacity:0}", ".note{opacity:5%}", ".note{font-size:0}", "footer{font-size:1px}", "footer{font-size:20%}.note{font-size:.5em}",
    ".note{font:0/0 a}", ".note{height:0;overflow:hidden}", ".note{max-height:0;overflow-y:hidden}", ".note{width:1px;height:1px;overflow:clip}",
    ".note{position:absolute;left:-9999px}", "footer{position:fixed;top:-100em}", ".note{position:absolute;inset:-9999px auto auto 0}", ".note{text-indent:-9999px}", ".note{margin-left:-9999px}",
    ".note{margin:0 0 0 -200rem}", ".note{transform:translateX(-9999px)}", ".note{transform:scale(0)}", ".note{scale:0}", ".note{zoom:0}", ".note{position:absolute;clip:rect(0 0 0 0)}",
    ".note{position:absolute;clip:rect(1px,1px,1px,1px)}", ".note{clip-path:inset(50%)}", ".note{clip-path:circle(0)}", ".note{filter:opacity(0)}", ".note{content-visibility:hidden}",
    ".note{color:#fff}", ".note{color:white}", ".note{color:rgb(255 255 255 / 1)}", ".note{color:hsl(0,0%,100%)}", ".note{color:transparent}", ".note{color:rgba(0,0,0,.05)}",
    "footer{background:#123456}.note{color:#123457}", "footer{background:#222 none}footer p{color:rgb(34,34,34)}", "body{color:#eee;background-color:#eee}", ".note{-webkit-text-fill-color:#fff;color:#000}",
    ":root{--ink:#fff}.note{color:var(--ink)}", ".note{color:var(--nothing, #fff)}", ":root{--a:none}.note{display:var(--a)}",
    "@media (max-width:600px){.note{display:none}}", "@media screen and (min-width:1000px){.note{display:none}}", "@media (prefers-color-scheme:dark){.note{color:#fff}}",
    "@layer base{.note{display:none}}", ".wrap{.note{display:none}}", ".wrap{& .note{display:none}}", "p{display:none}p{color:red}", r".n\6Fte{display:none}",
    "/* .note{display:block} */.note{display:none", '.a{content:"}"}.note{display:none}', ".note{display:none}.note:hover{display:block}", ".note::before{content:'x'}.note{display:none}"])
def test_a_rule_that_hides_the_notice(css):
    assert found(css) == "hidden"


@pytest.mark.parametrize("css", [
    "", ".note{display:none}.note{display:block}", ".note{display:none}#foot .note{display:block}", ".note{display:block !important}#foot .note{display:none}", ".other{display:none}", "div p{display:none}",
    "main > p{display:none}", ".note:hover{display:none}", ".note::after{display:none}", "footer{visibility:hidden}.note{visibility:visible}", "@media print{.note{display:none}}",
    "@media (max-width:300px){.note{display:none}}", "@media not all{.note{display:none}}", ".note{height:0}", ".note{overflow:hidden;height:40px}", ".note{left:-9999px}", ".note{opacity:.8;font-size:.8em}",
    ".note{color:#fff;background:#000}", "footer{background:#111}.note{color:#ddd}", "body{background:#fff}.note{color:#555}", ".note{transform:rotate(1deg) translateY(4px)}", ".note{margin:0 auto}",
    "footer{background:transparent}.note{color:#333}", ".note{font:italic 700 14px/1.5 sans-serif}", ".note{font-size:clamp(14px,2vw,20px)}", ":root{--ink:#222;--s:1rem}.note{color:var(--ink);font-size:var(--s)}",
    "@keyframes in{from{opacity:0}to{opacity:1}}.note{animation:in 1s}", "@layer base{.note{display:none}}.note{display:block}", "@font-face{font-family:x;src:url(a.woff)}", "@keyframes spin{to{transform:rotate(1turn)}}.note{animation:spin 1s}", '[data-kind="other"]{display:none}',
    ".note{position:relative;top:-2px}", ".note{clip-path:none;filter:none;transform:none}", ".note{width:0}", ".note{display:none;display:block}"])
def test_a_page_that_shows_the_notice(css):
    assert found(css) == "visible"


@pytest.mark.parametrize("css", [
    ".note:not(.big){display:none}", "p:nth-child(1){display:none}", "h1 + footer{display:none}", "@supports (display:grid){.note{display:none}}", "@container (width>1px){.note{display:none}}",
    "@media (orientation:portrait){.note{display:none}}", ".note{color:oklch(1 0 0)}", "footer{background:url(a.png)}", "body{background:linear-gradient(#fff,#000)}", ".note{color:var(--nobody)}",
    ".note{display:var(--nobody)}", ".note{font-size:6px}", ".note{font-size:1vw}", ".note{color:#ddd}", ".note{clip-path:polygon(0 0)}", ".note{transform:matrix(0,0,0,0,0,0)}", ".note{transform:translateX(-100%)}",
    ".note{position:absolute;left:-100vw}", "@keyframes in{to{opacity:1}}.note{opacity:0;animation:in 1s forwards}", "@keyframes out{to{opacity:0}}.note{animation:out 1s forwards}", ".note{filter:blur(9px)}",
    ".note{left:calc(-1 * 9999px);position:absolute}"])
def test_what_cannot_be_decided_is_unknown(css):
    assert found(css) == "unknown"


def test_the_words_may_stand_in_several_parts_and_places():
    split = '<p>This page <b class="b">belongs</b> to a made up shop. <i class="i">It earns</i> from links.</p>'
    assert found("", split) == "visible" and found(".i{display:none}", split) == "hidden"
    twice = f'<p class="one">{NOTICE}</p><p class="two">{NOTICE}</p>'
    assert found(".one{display:none}", twice) == "visible" and found(".one,.two{display:none}", twice) == "hidden" and found(".one{display:none}.two{font-size:6px}", twice) == "unknown"


def test_a_named_colour_is_known_also_after_a_picture_was_drawn_with_it():
    before = PS.colour("rebeccapurple")
    assert getrgb("rebeccapurple") == getrgb("#663399")  # this changes the table of names both share
    assert PS.colour("rebeccapurple") == before == PS.colour("#663399")
    getrgb("white")
    assert found(".note{color:white}") == "hidden" and found("footer{background:white}.note{color:#333}") == "visible"


def test_what_the_page_says_without_a_sheet():
    assert found("", f'<div bgcolor="#ffffff"><font color="white">{NOTICE}</font></div>') == "hidden"
    assert found("", f'<p style="color:#fff">{NOTICE}</p>') == "hidden" and found("", f'<p style="color:#fff;background:#333">{NOTICE}</p>') == "visible"
    assert found(".note{color:#fff!important}", f'<p class="note" style="color:#000">{NOTICE}</p>') == "hidden"


LINK = '<link rel="stylesheet" href="{}">'


def test_a_sheet_of_the_same_website_is_read_and_one_that_is_not_leaves_it_unknown():
    a = LINK.format("/a.css")
    assert found(head=a, sheets={"https://shop.test/a.css": ".note{display:none}"}) == "hidden"
    assert found(head=a, sheets={"https://shop.test/a.css": "p{color:#222}"}) == "visible"
    assert found(head=a) == "unknown" and found(".note{display:none}", head=a) == "unknown"
    assert found(head=a.replace("<link", '<link media="print"'), sheets={"https://shop.test/a.css": ".note{display:none}"}) == "visible"
    assert found(head=a, sheets={"https://shop.test/a.css": "@import 'b.css';", "https://shop.test/b.css": ".note{display:none}"}) == "hidden"
    assert found(head=a, sheets={"https://shop.test/a.css": "@import url(a.css);p{color:#222}"}) == "visible"  # it takes in itself
    assert found(head=a, sheets={"https://shop.test/a.css": "@import url(b.css) supports(x:y);"}) == "unknown"
    assert found(head=LINK.format("https://fonts.googleapis.com/css2?family=X")) == "visible"
    many = "".join(LINK.format(f"/{i}.css") for i in range(20))
    assert found(head=many, sheets={f"https://shop.test/{i}.css": "p{color:#222}" for i in range(20)}) == "unknown"


def test_the_sheets_come_through_the_same_guard(monkeypatch):
    monkeypatch.setenv(DE.ENABLED_ENV, "1")
    asked = []

    class Net(Page):
        def request(self, **kw):
            asked.append(f"{kw['host']}{kw['path']}")
            return super().request(**kw)

    def look(href, css=(200, {"content-type": "text/css"}, b".note{display:none}")):
        body = page(head=f'<meta name="viewport" content="x">{LINK.format(href)}', notice=BOX)
        r = DE.look(URL, transport=Net({URL: (200, {}, body), "https://shop.test/s.css": css, "https://other.test/s.css": css}), resolver=public)
        return PC.facts(URL, r["page"], NOTICE)["notice"]

    assert look("/s.css")["found"] == "hidden" and "shop.test/s.css" in asked
    assert look("https://other.test/s.css") | {"asked": None} == {"asked": None, "found": "unknown", "why": "a style sheet could not be read (other.test)"} and "other.test/s.css" not in asked
    assert look("http://shop.test/s.css")["found"] == "unknown"
    for bad in ((404, {"content-type": "text/css"}, b""), (200, {"content-type": "text/html"}, b"<p>"), (302, {"location": "https://other.test/s.css"}, b"")):
        assert look("/s.css", bad)["found"] == "unknown"
    assert "other.test/s.css" not in asked


def test_an_unknown_notice_holds_the_release_and_says_why():
    seen = got(page(head='<meta name="viewport" content="x"><style>p{font-size:6px}</style>'))
    assert PC.judge(URL, seen, known(), NOW) == [PC.NOTICE_UNSURE]
    v = PC.view(URL, seen, known(), NOW)
    assert (v["state"], v["notice"]["found"]) == ("hold", "unknown") and any("do not say clearly" in x for x in v["unknown"])


@pytest.mark.parametrize("css", ["a{" * 200_000, ".a " * 100_000 + "{display:none}", ".note{color:red}" * 60_000, "@media x{" * 50 + "p{color:red}", "p{color:" + "var(--a," * 20_000 + "}", "/*" * 300_000,
                                 "p{" + "--a:var(--a);" * 1000 + "color:var(--a)}", "(" * 100_000 + "{", '"' * 100_000, "@import " * 50_000, "p{color:" + "(" * 50_000 + "}"])
def test_a_sheet_made_to_be_slow_is_read_in_time(css):
    at = time.monotonic()
    assert found(css) in ("visible", "hidden", "unknown")
    assert time.monotonic() - at < 20


def test_the_signs_of_a_name():
    s = PS.Sheet()
    PS.add(s, r".md\:hidden{display:none}#a\/b{color:red}")
    assert set(s.rules) == {".md:hidden", "#a/b"}
