"""The mark on every piece made from test fixtures (Mission 44, operator OP-11, beyond RC4; sandbox, pre-T00).

Drawn stand-ins exist to test the engine. A picture, clip or thumbnail that contains one says so in the picture itself,
across its whole width: a file or a contact sheet that leaves the test folder can never be taken for AI output.
"""

from __future__ import annotations

import io
from functools import lru_cache

FIXTURE_PREFIX = "fixture_"  # provider_id of a fixture: "fixture_artwork", "fixture_narration", "fixture_presenter"
TEXT = "TEST FIXTURE: drawn stand-in, not AI output"
PARTLY = "TEST FIXTURE: contains stand-ins, not for publication"  # some of its media are real, some are not there
_RED, _WHITE = (196, 24, 24, 255), (255, 255, 255, 255)


def is_fixture(provider_id: str | None) -> bool:
    return str(provider_id or "").startswith(FIXTURE_PREFIX)


@lru_cache(maxsize=32)
def strip(width: int, height: int, words: str = TEXT) -> bytes:
    """A PNG as wide as the frame, to be laid over its upper edge."""
    from PIL import Image, ImageDraw, ImageFont

    from brain_nexus.media.render import engine

    data = engine.font_bytes()
    px = 8
    while px < height * 0.05 and ImageFont.truetype(io.BytesIO(data), px + 1).getlength(words) <= width * 0.94:
        px += 1
    font = ImageFont.truetype(io.BytesIO(data), px)
    h = 2 * max(6, round(px * 0.75))
    im = Image.new("RGBA", (width, h), _RED)
    ImageDraw.Draw(im).text((width / 2, h / 2), words, font=font, fill=_WHITE, anchor="mm")
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def burn(png: bytes, words: str = TEXT) -> bytes:
    from PIL import Image

    im = Image.open(io.BytesIO(png))
    mode = im.mode if im.mode in ("RGB", "RGBA") else "RGB"
    im = im.convert(mode)
    im.paste(Image.open(io.BytesIO(strip(*im.size, words))).convert(mode), (0, 0))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def sheet(png: bytes) -> bytes:
    """The mark above a contact sheet of fixture frames."""
    from PIL import Image

    im = Image.open(io.BytesIO(png)).convert("RGB")
    top = Image.open(io.BytesIO(strip(im.width, max(900, im.height)))).convert("RGB")
    out = Image.new("RGB", (im.width, im.height + top.height), "white")
    out.paste(top, (0, 0))
    out.paste(im, (0, top.height))
    buf = io.BytesIO()
    out.save(buf, format="PNG")
    return buf.getvalue()


__all__ = ["FIXTURE_PREFIX", "PARTLY", "TEXT", "burn", "is_fixture", "sheet", "strip"]
