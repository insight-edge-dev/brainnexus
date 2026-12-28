"""Looking at a finished MP4 (Mission 44, operator OP-16, beyond RC4; sandbox, pre-T00).

    python -m brain_nexus.media.creative.inspect_file video.mp4 --out folder [--production production.json]

A person decides whether a video is good; this puts in front of them what they have to look at, all of it measured in the
file itself: a frame of every second, the first frame after every cut, the sound as a curve with its loudness, the
captions against the speech, and a list of measured problems with their times. ``--production`` (the engine's result, or
its stored manifest) adds what was planned: scenes and shots, the measured words, the captions, the lip sync.
Nothing is changed, sent or approved, and a file without a measured problem is still only a file somebody has to watch.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

from brain_nexus.media.creative import watch as W

COLS, CELL = 6, 300
PER_SHEET = 30
SILENCE_DB, SILENCE_S = -45, 1.2
START_MS = 60
PAGE_STILL_MS = 4500
CAPTION_MS = 350  # a caption further than this from its words is out of step


def _run(args: list[str], cwd: Path) -> str:
    from brain_nexus.media.render import engine

    return engine.run_ffmpeg(args, cwd=cwd, timeout_s=900)


def _time(ms: float) -> str:
    return f"{int(ms // 60000)}:{ms / 1000 % 60:04.1f}"


def read_srt(text: str) -> list[tuple[int, int, str]]:
    def ms(x: str) -> int:
        h, m, s = x.replace(",", ".").split(":")
        return round((int(h) * 60 + int(m)) * 60_000 + float(s) * 1000)
    out = []
    for block in re.split(r"\n\s*\n", text.replace("\r", "").strip()):
        lines = block.split("\n")
        k = next((i for i, x in enumerate(lines) if "-->" in x), None)
        if k is not None:
            a, b = (p.strip().split(" ")[0] for p in lines[k].split("-->"))
            out.append((ms(a), ms(b), " ".join(lines[k + 1:]).strip()))
    return out


# ---- measuring ----------------------------------------------------------------------------------------------------
def sound(video: Path, work: Path) -> dict[str, Any]:
    from brain_nexus.media.creative import avsync
    from brain_nexus.media.loudness import parse_ebur128
    from brain_nexus.media.render import engine

    info = engine.probe(video)
    if not info.audio_codec:
        return {"present": False, "curve": [], "silences": [], "loudness": None, "peaks": 0}
    err = _run(["-loglevel", "info", "-i", str(video), "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"], work)
    quiet = _run(["-loglevel", "info", "-i", str(video), "-vn", "-af", f"silencedetect=noise={SILENCE_DB}dB:d={SILENCE_S}",
                  "-f", "null", "-"], work)
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", quiet)]
    ends = [float(x) for x in re.findall(r"silence_end: (-?[\d.]+)", quiet)]
    total = (info.duration_ms or 0) / 1000
    ends += [total] * (len(starts) - len(ends))
    c = avsync.curve(video, work, start_s=0, length_s=total)
    late = re.search(r"Audio: [^\n]*?, start (-?[\d.]+)", err)
    return {"present": True, "curve": c, "silences": [[round(max(0.0, a) * 1000), round(b * 1000)] for a, b in zip(starts, ends, strict=False)],
            "loudness": parse_ebur128(err).model_dump(mode="json"), "start_ms": round(float(late[1]) * 1000) if late else 0,
            "codec": info.audio_codec, "rate": info.sample_rate_hz,
            "channels": info.channels}


def picture(video: Path, size: tuple[int, int], work: Path) -> dict[str, Any]:
    """Cuts, black stretches and frozen stretches."""
    fs, _c = W.frames(video, size, work)
    ms = 1000 / W.FPS
    err = _run(["-loglevel", "info", "-i", str(video), "-an", "-vf", "blackdetect=d=0.15:pix_th=0.06,freezedetect=n=0.0008:d=2.5",
                "-f", "null", "-"], work)
    black = [[round(float(a) * 1000), round(float(b) * 1000)] for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", err)]
    fz = [float(x) for x in re.findall(r"freeze_start: ([\d.]+)", err)]
    fe = [float(x) for x in re.findall(r"freeze_end: ([\d.]+)", err)] + [len(fs) / W.FPS] * len(fz)
    return {"cuts_ms": [round(k * ms) for k in W.cuts(fs)], "black": black,
            "frozen": [[round(a * 1000), round(b * 1000)] for a, b in zip(fz, fe, strict=False)]}


def captions_against(cues: list[tuple[int, int, str]], words: list[tuple[str, int, int]]) -> list[dict[str, Any]]:
    """Every caption with the distance to the first and last of its words, followed in order."""
    def n(s: str) -> str:
        return "".join(c for c in s.lower() if c.isalnum() or "\u0900" <= c <= "\u097f")
    said = [(n(w), a, z) for w, a, z in words if n(w)]
    out, i = [], 0
    for a, z, text in cues:
        want = [n(w) for w in text.split() if n(w)]
        j = next((k for k in range(i, min(len(said), i + 40)) if [x[0] for x in said[k:k + min(3, len(want))]] == want[:3]), None)
        if j is None or not want:
            out.append({"start_ms": a, "end_ms": z, "text": text, "early_ms": None, "late_ms": None})
            continue
        last = min(len(said), j + len(want)) - 1
        out.append({"start_ms": a, "end_ms": z, "text": text, "early_ms": said[j][1] - a, "late_ms": z - said[last][2]})
        i = last + 1
    return out


def speech_windows(curve: list[float]) -> list[tuple[int, int]]:
    """Stretches of clear sound (speech over a quiet bed), without a transcript."""
    from brain_nexus.media.creative.avsync import STEP_MS

    if not curve:
        return []
    k = max(1, 40 // STEP_MS)
    v = [sum(curve[i:i + k]) / k for i in range(0, len(curve) - k + 1, k)]
    s = sorted(v)
    low, high = s[int(len(s) * 0.1)], s[int(len(s) * 0.95)]
    gate, out = low + (high - low) * 0.3, []
    for i, x in enumerate(v):
        if x <= gate or high - low < 0.02:
            continue
        a, z = i * k * STEP_MS, (i + 1) * k * STEP_MS
        if out and a - out[-1][1] <= 280:
            out[-1] = (out[-1][0], z)
        else:
            out.append((a, z))
    return [(a, z) for a, z in out if z - a >= 160]


# ---- pictures for the person ----------------------------------------------------------------------------------------
def _font(px: int) -> Any:
    """A font that also has Hindi letters and the rupee sign."""
    import io

    from PIL import ImageFont

    from brain_nexus.media.composer.captions import font_for

    return ImageFont.truetype(io.BytesIO(font_for(None, "hi").data), px)


def frame_sheets(video: Path, out: Path, work: Path, *, times: list[float], name: str, notes: dict[int, str]) -> list[str]:
    from PIL import Image, ImageDraw

    done = []
    f = _font(17)
    for s in range(0, len(times), PER_SHEET):
        part, ims = times[s:s + PER_SHEET], []
        for i, t in enumerate(part):
            p = work / f"f_{i:02d}.jpg"
            p.unlink(missing_ok=True)
            _run(["-y", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1", "-vf", f"scale={CELL}:-2", "-q:v", "3", p.name], work)
            ims.append(Image.open(p).convert("RGB") if p.is_file() else None)
        first = next((x for x in ims if x is not None), None)
        if first is None:
            continue
        cw, ch = first.width + 8, first.height + 46
        rows = -(-len(part) // COLS)
        sheet = Image.new("RGB", (COLS * cw, rows * ch), "#F4F4F4")
        d = ImageDraw.Draw(sheet)
        for i, (t, im) in enumerate(zip(part, ims, strict=True)):
            x, y = (i % COLS) * cw, (i // COLS) * ch
            if im is not None:
                sheet.paste(im, (x, y + 42))
            d.text((x + 2, y + 1), _time(t * 1000), fill="#111111", font=f)
            d.text((x + 2, y + 21), notes.get(s + i, "")[:34], fill="#555555", font=f)
        target = out / f"{name}_{s // PER_SHEET + 1:02d}.png"
        sheet.save(target)
        done.append(target.name)
    return done


def sound_sheet(out: Path, total_ms: int, snd: dict[str, Any], cuts: list[int], cues: list[tuple[int, int, str]],
                words: list[tuple[str, int, int]]) -> str:
    """The sound over time in rows of 20 s: curve, spoken words, captions and cuts under each other."""
    from PIL import Image, ImageDraw

    row_ms, w, h = 20_000, 1800, 190
    rows = max(1, -(-total_ms // row_ms))
    im = Image.new("RGB", (w + 20, rows * h + 34), "white")
    d, f = ImageDraw.Draw(im), _font(13)
    lufs = (snd.get("loudness") or {})
    d.text((10, 8), f"integrated {lufs.get('integrated_lufs')} LUFS, true peak {lufs.get('true_peak_dbtp')} dBTP   |   "
           "grey: sound, blue: spoken words, green: captions, red: cuts", fill="#111111", font=f)
    top = max(snd["curve"], default=0) or 1

    def x(ms: float, r: int) -> float:
        return 10 + (ms - r * row_ms) / row_ms * w
    from brain_nexus.media.creative.avsync import STEP_MS

    for r in range(rows):
        y = 34 + r * h
        a, z = r * row_ms, (r + 1) * row_ms
        part = snd["curve"][a // STEP_MS:z // STEP_MS]
        for px in range(w):
            seg = part[px * len(part) // w:(px + 1) * len(part) // w + 1] if len(part) == row_ms // STEP_MS else part[
                int(px * row_ms / w / STEP_MS):int((px + 1) * row_ms / w / STEP_MS) + 1]
            if seg:
                k = max(seg) / top * 42
                d.line((10 + px, y + 62 - k, 10 + px, y + 62 + k), fill="#B4BAC2")
        for s in range(a // 1000, z // 1000 + 1):
            d.line((x(s * 1000, r), y + 106, x(s * 1000, r), y + 111), fill="#888888")
            if s % 2 == 0:
                d.text((x(s * 1000, r) + 2, y + 104), str(s), fill="#888888", font=f)
        for i, (t, b, e) in enumerate(words):
            if a <= b < z:
                d.rectangle((x(b, r), y + 120, max(x(b, r) + 1, x(min(e, z), r) - 1), y + 126), fill="#2B6CB0")
                d.text((x(b, r), y + 128 + 13 * (i % 2)), t[:12], fill="#2B6CB0", font=f)
        for b, e, t in cues:
            if b < z and e > a:
                d.rectangle((x(max(a, b), r), y + 158, x(min(z, e), r) - 1, y + 164), fill="#2F855A")
                if b >= a:
                    d.text((x(b, r), y + 166), t[: max(4, int((e - b) / row_ms * w / 7))], fill="#2F855A", font=f)
        for c in cuts:
            if a <= c < z:
                d.line((x(c, r), y + 16, x(c, r), y + 166), fill="#C53030", width=2)
    im.save(out / "sound.png")
    return "sound.png"


# ---- all of it ------------------------------------------------------------------------------------------------------
def _planned(production: dict[str, Any] | None) -> dict[str, Any]:
    v = ((production or {}).get("production") or production or {}).get("video") or {}
    voice = (v.get("audio") or {}).get("provider_voice") or {}
    return {"video": v, "cues": read_srt(v.get("srt") or ""), "words": [
        (str(w[0]), int(w[1]), int(w[2])) for s in voice.get("sources") or [] for w in s.get("words") or []],
        "shots": [{**s, "unit_id": sc.get("unit_id")} for sc in v.get("scenes") or [] for s in sc.get("shots") or []]}


def inspect(video: Path, out: Path, *, production: dict[str, Any] | None = None, srt: str | None = None,
            every_s: float = 1.0) -> dict[str, Any]:
    from brain_nexus.media.render import engine

    out.mkdir(parents=True, exist_ok=True)
    video = video.resolve()
    info = engine.probe(video)
    total, size = int(info.duration_ms or 0), (info.width or 0, info.height or 0)
    if not info.video_codec or not total:
        raise ValueError(f"{video.name} has no picture or no length")
    plan = _planned(production)
    cues = read_srt(srt) if srt else plan["cues"]
    work = Path(tempfile.mkdtemp(prefix="bn-inspect-"))
    try:
        snd, pic = sound(video, work), picture(video, size, work)
        scenes = plan["video"].get("scenes") or []
        seen = W.watch(video, size, scenes, work)
        long = total > 180_000 or size[0] > size[1]
        problems: list[dict[str, Any]] = []

        def add(what: str, detail: str, at_ms: int | None = None) -> None:
            problems.append({"what": what, "detail": detail, "at_ms": at_ms})
        for part, ok, text in W.verdict(seen, long=long):
            if not ok:
                add(part, text, seen["longest_still_at_ms"] if part == "still" else None)
        for a, b in pic["black"]:
            add("black", f"black picture for {(b - a) / 1000:.1f} s", a)
        # a page of type or a chart may stand still while it is read; anything filmed may not
        page = ("type", "myth", "figure", "versus", "list", "item")
        for a, b in pic["frozen"]:
            if b - a < PAGE_STILL_MS and any(s["kind"] in page and s["start_ms"] <= a + 200 and b <= s["end_ms"] + 200 for s in plan["shots"]):
                continue
            add("frozen", f"nothing moves at all for {(b - a) / 1000:.1f} s", a)
        if not snd["present"]:
            add("sound", "the file has no sound")
        elif abs(snd["start_ms"]) > START_MS:
            add("sound", f"the sound track starts at {snd['start_ms'] / 1000:.2f} s: players may show it out of step", 0)
        for x in (snd["loudness"] or {}).get("findings") or ():
            add("loudness", x)
        for a, b in snd["silences"]:
            add("silence", f"silence for {(b - a) / 1000:.1f} s", a)
        against = captions_against(cues, plan["words"]) if plan["words"] else []
        for c in against:
            if c["early_ms"] is None:
                add("caption", f"its words were not found in the speech: {c['text'][:60]}", c["start_ms"])
            elif abs(c["early_ms"]) > CAPTION_MS:
                add("caption", f"{abs(c['early_ms'])} ms {'before' if c['early_ms'] > 0 else 'after'} its words: {c['text'][:60]}", c["start_ms"])
        for a, b, t in cues:
            if len(t) / max(0.1, (b - a) / 1000) > 21:
                add("caption", f"{len(t) / ((b - a) / 1000):.0f} characters a second, too fast to read: {t[:60]}", a)
        speech = speech_windows(snd["curve"])
        if cues and speech and not plan["words"]:  # no transcript: a caption while nobody speaks
            for a, b, t in cues:
                if not any(min(b, z) - max(a, s) > 0.3 * (b - a) for s, z in speech):
                    add("caption", f"stands while nobody seems to speak: {t[:60]}", a)
        lips = plan["video"].get("lip_sync") or []
        for x in lips:
            if x.get("lips_ms") is None or abs(x["lips_ms"]) > 60:
                add("lips", "could not be measured: watch it" if x.get("lips_ms") is None else
                    f"sound and lips differ by {x['lips_ms']} ms", x.get("at_ms"))
        notes = {}
        times = [t * every_s for t in range(int(total / 1000 / every_s) + 1) if t * every_s < total / 1000 - 0.05]
        for i, t in enumerate(times):
            s = next((s for s in plan["shots"] if s["start_ms"] <= t * 1000 < s["end_ms"]), None)
            notes[i] = f"{s['unit_id']}{s['key']} {s['kind']}" if s else ""
        sheets = frame_sheets(video, out, work, times=times, name="seconds", notes=notes)
        starts = [0.05, *((c + 180) / 1000 for c in pic["cuts_ms"] if c + 200 < total)]
        cut_sheets = frame_sheets(video, out, work, times=starts, name="after_cuts", notes={})
        wave_png = sound_sheet(out, total, snd, pic["cuts_ms"], cues, plan["words"])
        report = {
            "file": video.name, "duration_ms": total, "frame": list(size), "fps": info.fps, "video_codec": info.video_codec,
            "sound": {k: v for k, v in snd.items() if k != "curve"}, "speech": [list(x) for x in speech],
            "speech_share": round(sum(b - a for a, b in speech) / total, 3), "cuts_ms": pic["cuts_ms"], "watched": seen,
            "captions": against or [{"start_ms": a, "end_ms": b, "text": t} for a, b, t in cues], "lip_sync": lips,
            "problems": sorted(problems, key=lambda p: (p["at_ms"] is None, p["at_ms"] or 0)),
            "look_at": [*sheets, *cut_sheets, wave_png], "human_review": "REQUIRED"}
        (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        (out / "report.md").write_text(as_text(report), encoding="utf-8")
        return report
    finally:
        shutil.rmtree(work, ignore_errors=True)


def as_text(r: dict[str, Any]) -> str:
    w, snd = r["watched"], r["sound"]
    loud = snd.get("loudness") or {}
    head = [f"# {r['file']}", "", f"{r['frame'][0]}x{r['frame'][1]}, {r['fps']} fps, {_time(r['duration_ms'])}; "
            f"{w.get('pictures')} pictures, a new one every {w.get('mean_shot_ms', 0) / 1000:.1f} s, longest "
            f"{w.get('longest_still_ms', 0) / 1000:.1f} s; {loud.get('integrated_lufs')} LUFS, peak {loud.get('true_peak_dbtp')} dBTP; "
            f"speech in {r['speech_share']:.0%} of the time.", "", "## Measured problems", ""]
    rows = [f"- {_time(p['at_ms']) if p['at_ms'] is not None else 'whole file'}: {p['what']}: {p['detail']}" for p in r["problems"]] or [
        "- none measured. That is no verdict: watch the file."]
    lips = [f"- {_time(x.get('at_ms') or 0)}: sound {x['sound_ms']} ms, picture {x['picture_ms']} ms, difference {x['lips_ms']} ms"
            for x in r["lip_sync"]]
    return "\n".join([*head, *rows, *(["", "## Lip sync (sound and picture against the presenter's clip)", "", *lips] if lips else []),
                      "", "## Look at", "", *(f"- {x}" for x in r["look_at"]), "",
                      "Only a person can judge: faces and hands, whether lips fit the words, whether pictures fit what is said, "
                      "the voice, the pronunciation of names and figures, and whether one would keep watching.", ""])


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="What to look at in a finished MP4")
    p.add_argument("video", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--production", type=Path, help="the engine's result or its stored manifest (JSON)")
    p.add_argument("--srt", type=Path)
    p.add_argument("--every", type=float, default=1.0, help="seconds between two frames")
    a = p.parse_args(argv)
    prod = json.loads(a.production.read_text(encoding="utf-8")) if a.production else None
    r = inspect(a.video, a.out, production=prod, srt=a.srt.read_text(encoding="utf-8") if a.srt else None, every_s=a.every)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    print(as_text(r))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["as_text", "captions_against", "inspect", "read_srt", "speech_windows"]
