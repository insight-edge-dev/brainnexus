"""The brand's logo (Mission 45): what an upload may be, how it is cleaned and measured, and how it stands on a page. Synthetic
shapes only; the drawing of an SVG and the whole piece need the renderer and are skipped without it."""

from __future__ import annotations

import io

import pytest
from PIL import Image, ImageDraw

from brain_nexus.media.creative import logo as LG

SVG = b"""<?xml version="1.0"?><!-- drawn --><svg xmlns="http://www.w3.org/2000/svg" xmlns:x="urn:other" viewBox="0 0 300 100" onload="steal()">
<x:notes>private</x:notes><script>steal()</script><defs><linearGradient id="g"><stop offset="0" stop-color="#0A5"/></linearGradient></defs>
<style>.a{fill:#123456}</style><a href="https://example.org"><rect width="9" height="9"/></a>
<rect class="a" x="10" y="10" width="80" height="80" onclick="steal()" style="fill:url(#g)" data-secret="1"/><path d="M120 50H280V70H120Z" fill="url(https://example.org/x)"/></svg>"""


def picture(size=(600, 200), ink="#17385B", ground=None, box=(60, 40, 540, 160), fmt="PNG") -> bytes:
    im = Image.new("RGBA", size, ground or (0, 0, 0, 0))
    ImageDraw.Draw(im).rectangle(box, fill=ink)
    buf = io.BytesIO()
    (im if fmt == "PNG" else im.convert("RGB")).save(buf, fmt, **({"quality": 95} if fmt == "JPEG" else {}))
    return buf.getvalue()


def test_an_svg_keeps_its_shapes_and_loses_everything_else():
    out = LG.clean_svg(SVG).decode()
    for gone in ("script", "steal", "onload", "onclick", "example.org", "private", "data-secret", "<a", "drawn"):
        assert gone not in out, gone
    assert 'd="M120 50H280V70H120Z"' in out and "#123456" in out and "url(#g)" in out and 'width="1600"' in out


@pytest.mark.parametrize("bad,code", [
    (b'<!DOCTYPE svg [<!ENTITY a "b">]><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9"><path d="M0 0H9V9Z"/></svg>', "LOGO_NOT_SAFE"),
    (b'<?xml-stylesheet href="x.css"?><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9"><path d="M0 0H9V9Z"/></svg>', "LOGO_NOT_SAFE"),
    (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9"><style>@import url(x.css);</style><path d="M0 0H9V9Z"/></svg>', "LOGO_NOT_SAFE"),
    (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9"><style>p{background:url(//x/y)}</style><path d="M0 0H9V9Z"/></svg>', "LOGO_NOT_SAFE"),
    (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9"><text>Name</text></svg>', "LOGO_HAS_TEXT"),
    (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9"><image href="data:image/png;base64,AA"/></svg>', "LOGO_HAS_PICTURE"),
    (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9"><defs><g id="a"><use href="#b"/></g></defs><use href="#a"/></svg>', "LOGO_TOO_COMPLEX"),
    (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9"><script>x()</script></svg>', "LOGO_EMPTY"),
    (b'<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0H9V9Z"/></svg>', "LOGO_NOT_READABLE"),
    (b"<svg" + b" " * LG.MAX_SVG_BYTES + b"/>", "LOGO_TOO_LARGE"),
])
def test_an_svg_that_needs_more_than_shapes_is_refused_with_its_reason(bad, code):
    with pytest.raises(LG.LogoRefused) as e:
        LG.clean_svg(bad)
    assert e.value.code == code


@pytest.mark.parametrize("data,code", [
    (b"", "LOGO_TOO_LARGE"), (b"\x89PNG\r\n\x1a\n" + b"0" * LG.MAX_BYTES, "LOGO_TOO_LARGE"), (b"no picture", "LOGO_NOT_READABLE"),
    (picture((150, 80), box=(5, 5, 140, 70)), "LOGO_TOO_SMALL"), (picture((2600, 200), box=(0, 80, 2599, 130)), "LOGO_SHAPE_NOT_SUPPORTED"),
    (picture(ink=(0, 0, 0, 0), ground="#FFFFFF"), None), (picture(ink="#FFFFFF", ground="#FFFFFF"), "LOGO_EMPTY"),
])
def test_a_file_that_is_no_usable_logo_is_refused(data, code):
    if code is None:  # a hole in a white sheet is a shape as well
        assert LG.prepare(data)[1]["logo"]["transparent"]
        return
    with pytest.raises(LG.LogoRefused) as e:
        LG.prepare(data)
    assert e.value.code == code


def test_a_gif_is_no_logo():
    buf = io.BytesIO()
    Image.new("RGB", (400, 200), "#123456").save(buf, "GIF")
    with pytest.raises(LG.LogoRefused, match="PNG, SVG or JPEG"):
        LG.prepare(buf.getvalue())


def test_the_margins_go_and_the_shape_stays():
    png, m = LG.prepare(picture())
    lg = m["logo"]
    assert (lg["width"], lg["height"]) == (481, 121) == Image.open(io.BytesIO(png)).size and lg["transparent"] and lg["ground"] == ""
    assert lg["reads_on"] == {"dark": False, "light": True}  # dark blue is lost on a dark page
    jpg = LG.prepare(picture(ground="#FFFFFF", fmt="JPEG"))[1]["logo"]
    assert not jpg["transparent"] and jpg["ground"] == "#FFFFFF" and jpg["from"] == "JPEG" and 480 <= jpg["width"] <= 510


def test_nothing_of_the_file_but_its_picture_is_kept():
    im, buf = Image.open(io.BytesIO(picture())), io.BytesIO()
    from PIL.PngImagePlugin import PngInfo

    info = PngInfo()
    info.add_text("Author", "somebody private")
    im.save(buf, "PNG", pnginfo=info)
    assert b"somebody private" in buf.getvalue() and b"somebody private" not in LG.prepare(buf.getvalue())[0]


DARK, LIGHT = "#0D2136", "#F4F6F8"


def _mark(ink, variant="any", **kw):
    png, m = LG.prepare(picture(ink=ink, **kw))
    return LG.Mark.of(png, variant, m["logo"]["ground"])


def test_the_version_that_reads_on_the_ground_is_taken_else_a_plate():
    navy, white = _mark("#17385B", "on_light"), _mark("#FFFFFF", "on_dark")
    assert LG.choose((navy, white), (DARK,)) == (white, "") and LG.choose((navy, white), (LIGHT,)) == (navy, "")
    assert LG.choose((navy,), (DARK,)) == (navy, "#FFFFFF")  # the only version is lost there: a white plate, never another colour of the logo
    assert LG.choose((white,), (LIGHT,)) == (white, "#0B1118")
    assert LG.choose((_mark("#17385B", "on_dark"),), (DARK,))[1] == "#FFFFFF"  # what was said about a version is checked, not believed
    solid = _mark("#17385B", ground="#FFFFFF", fmt="JPEG")
    assert LG.choose((solid,), (DARK,))[1] == LG.choose((solid,), (LIGHT,))[1] == "#FFFFFF"  # its own ground goes on around it


@pytest.mark.parametrize("ink", ["#17385B", "#FFFFFF", "#D09A3A", "#C0392B", "#7F8C8D", "#000000"])
@pytest.mark.parametrize("ground", [DARK, LIGHT, "#1D4A73", "#5E121E", "#FFFFFF", "#000000", "#D09A3A"])
def test_a_logo_can_be_read_on_every_ground(ink, ground):
    m = _mark(ink)
    _m, plate = LG.choose((m,), (ground,))
    assert LG.readable(list(m.inks), plate or ground) >= LG.ENOUGH


@pytest.mark.parametrize("size,box", [((1200, 160), (20, 20, 1180, 140)), ((600, 200), (20, 20, 580, 180)), ((400, 400), (20, 20, 380, 380)), ((300, 500), (20, 20, 280, 480))])
@pytest.mark.parametrize("plate", ["", "#FFFFFF"])
def test_the_shape_of_a_logo_is_never_changed(size, box, plate):
    m = _mark("#17385B", size=size, box=box)
    for most in (90.0, 400.0):
        w, h, pad = LG.size(m, plate, 30, most)
        assert w <= most + 0.01 and h <= 53 and (w - 2 * pad) / (h - 2 * pad) == pytest.approx(m.ratio, rel=0.01)


def test_the_page_carries_the_logo_with_the_name_as_its_description():
    html, w, h = LG.mark((_mark("#FFFFFF"),), 'A "quoted" <name>', 30, (DARK,), 400)
    assert 'data-el="brand"' in html and "A &quot;quoted&quot; &lt;name&gt;" in html and "object-fit:contain" in html and w > h


@pytest.mark.skipif(not __import__("brain_nexus.media.creative.render", fromlist=["x"]).available(), reason="no page renderer here")
def test_an_svg_becomes_a_transparent_png():
    png, m = LG.prepare(SVG)
    lg = m["logo"]
    assert lg["from"] == "SVG" and lg["transparent"] and 3 < lg["ratio"] < 4 and {c["colour"] for c in lg["inks"]} & {"#00AA55"}
    assert Image.open(io.BytesIO(png)).format == "PNG"


@pytest.mark.parametrize("fmt,aspect", [("youtube_thumbnail", "16:9"), ("youtube_thumbnail", "9:16"), ("educational_graphic", "1:1"), ("educational_graphic", "4:5")])
def test_every_still_carries_the_logo_instead_of_the_written_name(fmt, aspect):
    from brain_nexus.media.creative import html as H
    from brain_nexus.tests.test_m44_stills import _brief, _spec

    s, _ = _spec(_brief(fmt, "forex"), aspect)
    s.brand_name, s.logos = "Harbour Learning", (_mark("#17385B"),)
    page = H.page_html(s)
    assert page.count('data-el="brand"') == 1 and 'data-logo="any"' in page and ">Harbour Learning<" not in page and 'alt="Harbour Learning"' in page


def test_the_logo_keeps_its_place_in_the_fine_print_and_signs_the_last_page_of_a_film():
    from brain_nexus.media.creative import shots as SH
    from brain_nexus.tests.test_m45_creative_quality import _page

    s = _page("Northlight")
    plain = SH.quiet_h(s, 940.0)
    s.logos = (_mark("#17385B"),)
    assert plain <= SH.quiet_h(s, 940.0) <= plain + 60  # the fine print makes room for it
    a = SH.Area(60, 100, 940.0, 1300, 1400, SH.quiet_h(s, 940.0))
    dark, light = SH.quiet(s, a, "#FFFFFF"), SH.quiet(s, a, "#0B1B2B")
    assert "background:#FFFFFF" in dark and "background:#FFFFFF" not in light  # a plate only where it could not be read
    assert "position:absolute" not in dark and ">Northlight<" not in dark
    s.brand_card = True
    assert 'data-el="brand"' in SH._signed(s, "#FFFFFF") and 'data-el="brand"' not in SH.quiet(s, a, "#FFFFFF")


def test_every_slide_of_a_set_carries_the_same_logo():
    from brain_nexus.media.creative import html as H
    from brain_nexus.tests.test_m45_creative_quality import _slides

    specs, _pages = _slides()
    for s in specs:
        s.logos = (_mark("#17385B", "on_light"), _mark("#FFFFFF", "on_dark"))
    pages = [H.page_html(s) for s in specs]
    assert {p.count('data-el="brand"') for p in pages} == {1} and len({p.split('data-logo="')[1][:8] for p in pages}) == 1
    assert all(">Sample School<" not in p for p in pages)
