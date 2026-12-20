"""Deterministic local previews (Batch 6 lane D, sandbox, pre-T00).

What is *actually rendered* here, with the standard library only:

* ``storyboard_svg``: an SVG contact sheet, one labelled panel per scene (id, duration, on-screen text). Text is
  XML-escaped; no external references, scripts or fonts are embedded.
* ``layout_png``: a small PNG wireframe of a frame (background, safe zone, headline band) encoded with ``zlib`` +
  ``struct``. It contains no text, imagery or brand marks: a layout check, not a creative.

Nothing here renders video, audio, generated imagery or a final thumbnail; those remain manifest-only.
"""

from __future__ import annotations

import struct
import zlib
from xml.sax.saxutils import escape

from brain_nexus.media.timeline import Storyboard

PANEL_W, PANEL_H, COLS = 240, 180, 4


def storyboard_svg(sb: Storyboard) -> str:
    rows = (len(sb.scenes) + COLS - 1) // COLS
    w, h = COLS * PANEL_W, rows * PANEL_H + 40
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
             f'<rect width="{w}" height="{h}" fill="#111"/>',
             f'<text x="8" y="24" fill="#eee" font-family="monospace" font-size="14">'
             f'{escape(sb.storyboard_id)} v{sb.version} - {sb.frame[0]}x{sb.frame[1]} @ {sb.fps}fps - '
             f'{sb.duration_ms}ms - PREVIEW (not a render)</text>']
    t = 0
    for i, s in enumerate(sb.scenes):
        x, y = (i % COLS) * PANEL_W, 40 + (i // COLS) * PANEL_H
        fill = "#2a4" if s.asset_sha256 else "#555"
        parts += [f'<rect x="{x + 6}" y="{y + 6}" width="{PANEL_W - 12}" height="{PANEL_H - 12}" fill="{fill}" '
                  f'stroke="#ccc"/>',
                  f'<text x="{x + 14}" y="{y + 28}" fill="#fff" font-family="monospace" font-size="12">'
                  f'{i + 1}. {escape(s.scene_id)} [{t}-{t + s.duration_ms}ms]</text>',
                  f'<text x="{x + 14}" y="{y + 50}" fill="#fff" font-family="monospace" font-size="11">'
                  f'{escape(s.on_screen_text[:32])}</text>',
                  f'<text x="{x + 14}" y="{y + PANEL_H - 20}" fill="#ddd" font-family="monospace" font-size="10">'
                  f'{"asset " + s.asset_sha256[:10] if s.asset_sha256 else "placeholder (no asset)"}</text>']
        t += s.duration_ms
    parts.append("</svg>")
    return "".join(parts)


def _png(width: int, height: int, rows: list[bytes]) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + r for r in rows)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def layout_png(width: int, height: int, safe_zone: dict[str, int], *, scale: int = 4) -> bytes:
    """Wireframe at 1/``scale`` size: dark background, safe zone in grey, headline band in the top third."""
    w, h = max(1, width // scale), max(1, height // scale)
    top, bottom = safe_zone.get("top_px", 0) // scale, h - safe_zone.get("bottom_px", 0) // scale
    left, right = safe_zone.get("left_px", 0) // scale, w - safe_zone.get("right_px", 0) // scale
    band_top, band_bottom = top + (bottom - top) // 6, top + (bottom - top) // 3
    bg, safe, band = b"\x20\x20\x20", b"\x60\x60\x60", b"\xc0\x90\x30"
    rows = []
    for y in range(h):
        if top <= y < bottom:
            px = band if band_top <= y < band_bottom else safe
            rows.append(bg * left + px * max(0, right - left) + bg * max(0, w - right))
        else:
            rows.append(bg * w)
    return _png(w, h, rows)


__all__ = ["layout_png", "storyboard_svg"]
