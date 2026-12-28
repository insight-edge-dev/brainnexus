"""Locally made stand-in media for the Mission 44 composition tests: TEST FIXTURES, never AI output.

* ``photo``  a photographic-looking still life (soft window light, depth blur, grain), drawn with Pillow;
* ``speech`` a speech-like recording of a text: voiced syllables, breathing pauses at the punctuation; with the true
             time of every word, which a real recording does not come with;
* ``head``   a talking-head-shaped clip (a drawn figure whose mouth follows the sound), optionally on a green screen.
"""

from __future__ import annotations

import io
import math
import random
import subprocess
import wave
from array import array
from pathlib import Path

FIXTURE = "TEST FIXTURE (drawn locally, not AI output)"
SR = 24_000


def _blur(im, r):
    from PIL import ImageFilter

    return im.filter(ImageFilter.GaussianBlur(r))


def photo(seed: int = 1, size: tuple[int, int] = (1024, 1536), *, subject: str = "jar", bright: bool = False,
          cx: float = 0.5, base: float = 0.84) -> bytes:
    """``subject``: jar | plant | blocks | umbrella; it stands on ``base`` (share of the height; default: the subject is
    in the lower half and the upper part stays calm)."""
    from PIL import Image, ImageChops, ImageDraw

    r = random.Random(seed)
    w, h = size
    s = 4  # painted at a quarter, then scaled: soft like a lens
    W, H = w // s * 2, h // s * 2
    wall = [(70, 84, 96), (112, 92, 78), (52, 74, 70), (96, 84, 104)][seed % 4]
    if bright:
        wall = tuple(min(255, c + 120) for c in wall)
    table = [(126, 92, 62), (88, 70, 58), (150, 120, 92), (74, 62, 58)][(seed // 2) % 4]
    im = Image.new("RGB", (W, H), wall)
    d = ImageDraw.Draw(im)
    for _ in range(26):  # out-of-focus lights and shelves behind
        x, y, q = r.uniform(0, W), r.uniform(0, H * 0.62), r.uniform(0.02, 0.09) * W
        k = r.uniform(-26, 46)
        d.ellipse((x - q, y - q, x + q, y + q), fill=tuple(max(0, min(255, round(c + k * f))) for c, f in zip(
            wall, (1.2, 1.0, 0.75), strict=True)))
    im = _blur(im, W * 0.035)
    light = Image.linear_gradient("L").rotate(90).resize((W, H))
    im = Image.composite(ImageChops.add(im, Image.new("RGB", (W, H), (58, 46, 30))), im, light)
    hy = round(H * (base - 0.14))
    t = Image.new("RGB", (W, H - hy), table)
    td = ImageDraw.Draw(t)
    for i in range(60):
        y = r.uniform(0, H - hy)
        td.line((0, y, W, y + r.uniform(-6, 6)), fill=tuple(max(0, c + r.randint(-14, 14)) for c in table), width=r.randint(1, 4))
    im.paste(_blur(t, 1.6), (0, hy))
    edge = im.crop((0, hy - 14, W, hy + 14))
    im.paste(_blur(edge, 7), (0, hy - 14))
    X, B = W * cx, H * base  # where the subject stands
    q = W * (0.2 if h > w else 0.17 if h == w else 0.13)  # the whole subject fits its side
    sh = Image.new("L", (W, H), 0)
    ImageDraw.Draw(sh).ellipse((X - q * 1.1, B - q * 0.16, X + q * 1.9, B + q * 0.26), fill=165)
    im = Image.composite(Image.new("RGB", (W, H), tuple(c // 4 for c in table)), im, _blur(sh, W * 0.03))

    def solid(poly, fill, kind="polygon", shade=0.55):
        m = Image.new("L", (W, H), 0)
        md = ImageDraw.Draw(m)
        md.rounded_rectangle(poly, radius=q * 0.16, fill=255) if kind == "rect" else md.ellipse(
            poly, fill=255) if kind == "ellipse" else md.polygon(poly, fill=255)
        x0, y0, x1, y1 = m.getbbox() or (0, 0, 1, 1)
        g = Image.linear_gradient("L").rotate(90).resize((max(1, x1 - x0), max(1, y1 - y0)))
        full = Image.new("L", (W, H), 0)
        full.paste(g, (x0, y0))
        lit = tuple(min(255, round(c * 1.25 + 22)) for c in fill)
        dark = tuple(round(c * shade) for c in fill)
        nonlocal im
        im = Image.composite(Image.composite(Image.new("RGB", (W, H), dark), Image.new("RGB", (W, H), lit), full), im,
                             _blur(m, 1.2))
    if subject == "jar":
        solid((X - q, B - q * 2.3, X + q, B), (172, 196, 196), "rect", 0.62)
        solid((X - q * 0.88, B - q * 1.25, X + q * 0.88, B - q * 0.1), (190, 122, 58), "rect")
        solid((X - q * 0.8, B - q * 2.55, X + q * 0.8, B - q * 2.2), (140, 104, 70), "rect")
    elif subject == "plant":
        for a in range(-4, 5):
            tip = (X + a * q * 0.42, B - q * (3.0 - abs(a) * 0.24))
            solid([(X - q * 0.1, B - q), (X + (tip[0] - X) * 0.5 - q * 0.22, B - q * 2), tip,
                   (X + (tip[0] - X) * 0.5 + q * 0.22, B - q * 1.9), (X + q * 0.1, B - q)], (66, 128, 74))
        solid([(X - q * 0.8, B - q * 1.15), (X + q * 0.8, B - q * 1.15), (X + q * 0.56, B), (X - q * 0.56, B)],
              (188, 104, 66))
    elif subject == "blocks":
        for i, k in enumerate((0.7, 1.25, 1.9, 2.6)):
            x = X - q * 1.5 + i * q * 0.8
            solid((x, B - q * k, x + q * 0.68, B), [(206, 160, 92), (198, 142, 76), (186, 122, 62), (172, 104, 52)][i],
                  "rect")
    else:
        solid((X - q * 1.6, B - q * 3.1, X + q * 1.6, B - q * 0.9), (186, 58, 52), "ellipse")
        im.paste(im.crop((0, round(B - q * 1.45), W, round(B - q * 1.44))).resize((W, 1)), (0, round(B - q * 1.45)))
        solid((X - q * 0.05, B - q * 2, X + q * 0.05, B), (70, 54, 44), "rect")
    im = im.resize((w, h), Image.Resampling.BICUBIC)
    grain = Image.effect_noise((w // 2, h // 2), 26).resize((w, h))
    im = Image.blend(im, Image.merge("RGB", (grain, grain, grain)), 0.045)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def speech(text: str, *, wps: float = 2.7, seed: int = 1, lead_ms: int = 180, tail_ms: int = 260, pitch: float = 128.0
           ) -> tuple[bytes, list[tuple[str, int, int]]]:
    """``(WAV bytes, [(word, start ms, end ms)])``. Uneven like a person: words differ in length, stops in depth."""
    r = random.Random(seed)
    words = text.split()
    weight = [max(2, sum(c.isalnum() or "\u0900" <= c <= "\u097f" for c in w)) + 1.5 for w in words]
    pause = [r.uniform(330, 520) if w.rstrip("\"'").endswith((".", "?", "!", "।")) else r.uniform(150, 260)
             if w.endswith((",", ";", ":")) else 0 for w in words]
    pause[-1] = 0
    voiced = max(250.0 * len(words) * 0.5, len(words) / wps * 1000 - sum(pause))
    buf = array("h", bytes(2 * (lead_ms * SR // 1000)))
    out, t = [], float(lead_ms)
    phase = 0.0
    for w, k, p in zip(words, weight, pause, strict=True):
        ms = voiced * k / sum(weight) * r.uniform(0.86, 1.14)
        out.append((w, round(t), round(t + ms * 0.96)))
        n = int(ms * SR / 1000)
        syl = max(1, round(k / 3.2))
        f0 = pitch * r.uniform(0.9, 1.15)
        for i in range(n):
            x = i / n
            env = (0.25 + 0.75 * abs(math.sin(math.pi * syl * x))) * min(1, x * 14, (1 - x) * 14)
            phase += 2 * math.pi * f0 * (1 + 0.05 * math.sin(x * 5)) / SR
            v = math.sin(phase) + 0.6 * math.sin(2 * phase) + 0.45 * math.sin(5 * phase) + 0.2 * r.uniform(-1, 1)
            buf.append(int(6200 * env * v))
        t += ms
        gap = int(p * SR / 1000)
        buf.extend([r.randint(-14, 14) for _ in range(gap)])
        t += p
    buf.extend([0] * (tail_ms * SR // 1000))
    b = io.BytesIO()
    with wave.open(b, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(SR)
        f.writeframes(buf.tobytes())
    return b.getvalue(), out


def head(wav: bytes | None, work: Path, *, size: tuple[int, int] = (540, 960), fps: int = 25, green: bool = False,
         seconds: float | None = None, name: str = "head", at: float = 0.5, close: bool = True) -> bytes:
    """An MP4 of a drawn figure, head and shoulders, whose mouth follows ``wav`` (kept as its sound). ``at``: where it
    stands across the frame; ``close``: a large head, otherwise a medium shot as presenter services deliver it."""
    from PIL import Image, ImageDraw

    from brain_nexus.media.render import engine

    work.mkdir(parents=True, exist_ok=True)
    w, h = size
    lv = [0.0]
    if wav is not None:
        with wave.open(io.BytesIO(wav)) as f:
            sr, raw = f.getframerate(), array("h", f.readframes(f.getnframes()))
        step = sr // fps
        lv = [sum(abs(x) for x in raw[i:i + step:8]) / (step / 8) / 5000 for i in range(0, len(raw), step)]
        (work / f"{name}.wav").write_bytes(wav)
    n = round((seconds or len(lv) / fps) * fps)
    if green:
        bg = Image.new("RGB", (w, h), (0, 200, 60))
    else:
        bg = Image.open(io.BytesIO(photo(6, (w * 2, h * 2), subject="blocks", cx=2.5))).resize((w, h))
        bg = _blur(bg, 7)

    def frame(mouth: int, bob: int):
        im = bg.copy()
        big = Image.new("RGBA", (w * 2, h * 2), (0, 0, 0, 0))
        d = ImageDraw.Draw(big)
        c, y = w * 2 * at, h * 2 * (0.36 if close else 0.33) + bob * 2
        q = min(w, h * 0.6) * (0.42 if close else 0.27)
        d.ellipse((c - q * 2.3, y + q * 1.75, c + q * 2.3, y + q * 6.5), fill=(38, 58, 92))
        d.polygon([(c - q * 0.5, y + q * 1.8), (c + q * 0.5, y + q * 1.8), (c, y + q * 3.1)], fill=(240, 240, 236))
        d.rounded_rectangle((c - q * 0.42, y + q * 0.8, c + q * 0.42, y + q * 2.05), radius=q * 0.3, fill=(170, 118, 88))
        d.ellipse((c - q * 1.08, y - q * 1.5, c + q * 1.08, y + q * 0.9), fill=(44, 32, 28))
        d.ellipse((c - q * 0.9, y - q * 1.12, c + q * 0.9, y + q * 1.3), fill=(196, 142, 108))
        d.pieslice((c - q * 1.0, y - q * 1.45, c + q * 1.0, y + q * 0.35), 180, 360, fill=(44, 32, 28))
        for sx in (-1, 1):
            e = c + sx * q * 0.38
            d.ellipse((e - q * 0.15, y - q * 0.1, e + q * 0.15, y + q * 0.1), fill=(250, 250, 248))
            d.ellipse((e - q * 0.07, y - q * 0.08, e + q * 0.07, y + q * 0.08), fill=(40, 30, 28))
            d.line((e - q * 0.2, y - q * 0.27, e + q * 0.2, y - q * 0.27), fill=(44, 32, 28), width=round(q * 0.07))
        o = q * (0.05 + 0.085 * mouth)
        d.ellipse((c - q * 0.3, y + q * 0.74 - o, c + q * 0.3, y + q * 0.74 + o), fill=(120, 48, 48))
        im.paste(big.resize((w, h), Image.Resampling.LANCZOS), (0, 0), big.resize((w, h), Image.Resampling.LANCZOS))
        return im.tobytes()
    cache: dict[tuple[int, int], bytes] = {}
    snd = ["-i", f"{name}.wav"] if wav is not None else []
    tail = ["-c:a", "aac", "-b:a", "128k"] if wav is not None else ["-an"]
    p = subprocess.Popen([engine.ffmpeg_path(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s",
                          f"{w}x{h}", "-r", str(fps), "-i", "-", *snd, "-c:v", "libx264", "-preset", "veryfast", "-crf",
                          "20", "-pix_fmt", "yuv420p", *tail, f"{name}.mp4"], cwd=work, stdin=subprocess.PIPE)
    for i in range(n):
        k = (min(3, int((lv[i] if i < len(lv) else 0) * 5)), round(2 * math.sin(i / fps * 1.7)))
        if k not in cache:
            cache[k] = frame(*k)
        p.stdin.write(cache[k])  # type: ignore[union-attr]
    p.stdin.close()  # type: ignore[union-attr]
    if p.wait():
        raise RuntimeError("ffmpeg could not make the fixture clip")
    return (work / f"{name}.mp4").read_bytes()


__all__ = ["FIXTURE", "head", "photo", "speech"]
