"""Mission 45 (operator-approved beyond RC4; sandbox, pre-T00): the text of files a person supplies (PDF, XLSX, PPTX), the
measured values of a picture, and the lines of a transcript.

The files are untrusted. PDF, office and picture files are read in a separate process (the pattern of ``safe_parse``:
isolated Python, empty environment, wall-clock limit, on POSIX also processor, memory and file limits), so a crash, a
hang or a memory blow-up ends the child and never the worker. Nothing is executed, no link or external reference is
followed, no file is unpacked to disk.

* Archives (every office file is one): the list of parts is checked first: number, unpacked size, ratio, names that point
  outside, encryption. Files with macros are refused.
* PDF: at most ``pages`` pages, protected files are refused, a file whose pages hold no text (a scan) says so.
* XLSX: stored values only (formulas are not calculated), at most ``rows`` rows. PPTX: the text and notes of each slide.
* Pictures: size, main colours, brightness. What a picture shows is described by a person, never guessed here.

Only the standard library is imported at module level: the child loads this file by its path.
"""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import zipfile
from dataclasses import asdict, dataclass
from typing import Any
from xml.parsers import expat

_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")


class DocumentRefused(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message


@dataclass(frozen=True)
class DocumentLimits:
    max_bytes: int = 20 * 1024 * 1024
    parts: int = 3000                       # files inside an archive
    unpacked: int = 120 * 1024 * 1024       # all of them together
    ratio: int = 200                        # unpacked : packed, for parts above 1 MB
    xml_part: int = 40 * 1024 * 1024
    pages: int = 400
    rows: int = 5000
    columns: int = 40
    chars: int = 1_500_000
    pixels: int = 60_000_000
    timeout_s: float = 60.0
    memory_mb: int = 1024                   # POSIX child only


def clean(s: str) -> str:
    return _CTRL.sub("", s)


# ---- archives -------------------------------------------------------------------------------------------------------
def check_archive(data: bytes, lim: DocumentLimits = DocumentLimits()) -> zipfile.ZipFile:
    """The opened archive after its list of parts was checked. Only the list is read; nothing is unpacked."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = z.infolist()
    except (zipfile.BadZipFile, ValueError, OSError, NotImplementedError):
        raise DocumentRefused("DOCUMENT_INVALID", "the file is damaged or not what its name says") from None
    if len(infos) > lim.parts:
        raise DocumentRefused("ARCHIVE_TOO_LARGE", f"the file holds more than {lim.parts} parts")
    total = 0
    for i in infos:
        name = i.filename.replace("\\", "/")
        if name.startswith("/") or re.match(r"^[A-Za-z]:", name) or ".." in name.split("/"):
            raise DocumentRefused("ARCHIVE_PATH_REFUSED", "the file holds a part whose name points outside the file")
        if i.flag_bits & 0x1:
            raise DocumentRefused("DOCUMENT_PROTECTED", "the file is protected with a password")
        if name.lower().rsplit("/", 1)[-1] in ("vbaproject.bin", "vbadata.xml"):
            raise DocumentRefused("MACROS_REFUSED", "the file contains macros; save it without macros")
        total += i.file_size
        if total > lim.unpacked or (i.file_size > 1024 * 1024 and i.file_size > lim.ratio * max(1, i.compress_size)):
            raise DocumentRefused("ARCHIVE_TOO_LARGE", "the file unpacks to far more than a document needs")
    return z


def _part(z: zipfile.ZipFile, name: str, lim: DocumentLimits) -> bytes | None:
    try:
        with z.open(name) as f:
            out = f.read(lim.xml_part + 1)  # never trust the size the list states
    except KeyError:
        return None
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, OSError):
        raise DocumentRefused("DOCUMENT_INVALID", "a part of the file is damaged") from None
    if len(out) > lim.xml_part:
        raise DocumentRefused("ARCHIVE_TOO_LARGE", "a part of the file is too large")
    return out


def _xml(data: bytes, start: Any, end: Any = None, chars: Any = None) -> None:
    def refuse(*_a: Any) -> None:
        raise DocumentRefused("DTD_REFUSED", "the file declares XML entities, which are refused")

    p = expat.ParserCreate(namespace_separator=" ")
    p.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    p.StartDoctypeDeclHandler = p.EntityDeclHandler = p.ExternalEntityRefHandler = refuse
    p.StartElementHandler = start
    if end:
        p.EndElementHandler = end
    if chars:
        p.CharacterDataHandler = chars
    try:
        p.Parse(data, True)
    except expat.ExpatError:
        raise DocumentRefused("DOCUMENT_INVALID", "a part of the file is not readable") from None


# ---- presentations --------------------------------------------------------------------------------------------------
def _paragraphs(xml: bytes) -> list[str]:
    out: list[str] = []
    buf: list[str] = []
    st = {"t": False}

    def start(name: str, _a: dict[str, str]) -> None:
        local = name.rsplit(" ", 1)[-1]
        if local == "p":
            buf.clear()
        elif local == "t":
            st["t"] = True
        elif local in ("br", "tab"):
            buf.append(" ")

    def end(name: str) -> None:
        local = name.rsplit(" ", 1)[-1]
        if local == "t":
            st["t"] = False
        elif local == "p" and (line := re.sub(r"\s+", " ", "".join(buf)).strip()):
            out.append(line)

    _xml(xml, start, end, lambda s: buf.append(s) if st["t"] else None)
    return out


def _relations(z: zipfile.ZipFile, name: str, lim: DocumentLimits) -> dict[str, tuple[str, str]]:
    folder, leaf = name.rsplit("/", 1)
    raw = _part(z, f"{folder}/_rels/{leaf}.rels", lim)
    out: dict[str, tuple[str, str]] = {}

    def start(tag: str, a: dict[str, str]) -> None:
        if tag.rsplit(" ", 1)[-1] == "Relationship" and a.get("TargetMode") != "External":
            path = a.get("Target", "")
            steps = [] if path.startswith("/") else folder.split("/")
            for s in path.strip("/").split("/"):
                steps = steps[:-1] if s == ".." else [*steps, s]
            out[a.get("Id", "")] = (a.get("Type", "").rsplit("/", 1)[-1], "/".join(steps))

    if raw:
        _xml(raw, start)
    return out


def _pptx(data: bytes, lim: DocumentLimits) -> dict[str, Any]:
    with check_archive(data, lim) as z:
        main = _part(z, "ppt/presentation.xml", lim)
        if main is None:
            raise DocumentRefused("DOCUMENT_INVALID", "the file is not a readable presentation")
        order: list[str] = []

        def start(tag: str, a: dict[str, str]) -> None:
            if tag.rsplit(" ", 1)[-1] == "sldId":
                order.extend(v for k, v in a.items() if k.endswith(" id"))

        _xml(main, start)
        rel = _relations(z, "ppt/presentation.xml", lim)
        slides = [rel[i][1] for i in order if i in rel]
        sections = []
        for n, path in enumerate(slides[:lim.pages], 1):
            raw = _part(z, path, lim)
            lines = _paragraphs(raw) if raw else []
            notes: list[str] = []
            for kind, target in _relations(z, path, lim).values():
                if kind == "notesSlide" and (raw := _part(z, target, lim)):
                    notes = [x for x in _paragraphs(raw) if x != str(n)]
            body = "\n".join(lines) + ("\n\nSpeaker notes: " + " ".join(notes) if notes else "")
            if body.strip():
                title = f"Slide {n}" + (f": {lines[0][:120]}" if lines else "")
                sections.append({"title": title, "text": body.strip()})
        return {"sections": sections, "measured": {"slides": len(slides), "slides_without_text": len(slides) - len(sections)},
                "truncated": len(slides) > lim.pages}


# ---- tables ---------------------------------------------------------------------------------------------------------
def table_sections(name: str, rows: list[list[str]], lim: DocumentLimits, per_section: int = 40) -> list[dict[str, str]]:
    """Rows as sentences "column: value", so that a row is understood without the head of its table."""
    rows = [[re.sub(r"\s+", " ", clean(c)).strip()[:2000] for c in r[:lim.columns]] for r in rows]
    rows = [r for r in rows if any(r)]
    if not rows:
        return []
    head, body = (rows[0], rows[1:]) if len(rows) > 1 else ([], rows)
    lines = ["; ".join(f"{head[i]}: {c}" if i < len(head) and head[i] else c for i, c in enumerate(r) if c) for r in body]
    out = []
    for at in range(0, len(lines), per_section):
        part = lines[at:at + per_section]
        label = name if len(lines) <= per_section else f"{name}, rows {at + 2} to {at + 1 + len(part)}"
        out.append({"title": label, "text": "\n".join(part)})
    return out


def _xlsx(data: bytes, lim: DocumentLimits) -> dict[str, Any]:
    check_archive(data, lim).close()
    from openpyxl import load_workbook

    def show(v: Any) -> str:
        if v is None:
            return ""
        if hasattr(v, "isoformat"):
            return v.isoformat().replace("T00:00:00", "")
        if isinstance(v, float):
            return str(int(v)) if v.is_integer() else f"{v:.10g}"
        return str(v)

    try:
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
    except Exception:  # noqa: BLE001 - the library raises many kinds for a damaged file
        raise DocumentRefused("DOCUMENT_INVALID", "the file is not a readable workbook") from None
    sections: list[dict[str, str]] = []
    used, truncated, hidden = 0, False, 0
    for sheet in book.worksheets:
        if sheet.sheet_state != "visible":
            hidden += 1
            continue
        rows = []
        for r in sheet.iter_rows(max_col=lim.columns, values_only=True):
            if used >= lim.rows:
                truncated = True
                break
            used += 1
            rows.append([show(v) for v in r])
        sections += table_sections(f"Sheet {sheet.title}", rows, lim)
    return {"sections": sections, "truncated": truncated,
            "measured": {"sheets": len(book.worksheets), "hidden_sheets_left_out": hidden, "rows": used}}


# ---- PDF ------------------------------------------------------------------------------------------------------------
def _pdf(data: bytes, lim: DocumentLimits) -> dict[str, Any]:
    if b"%PDF-" not in data[:1024]:
        raise DocumentRefused("DOCUMENT_INVALID", "the file is not a PDF")
    import logging

    from pypdf import PdfReader

    logging.getLogger("pypdf").setLevel(logging.CRITICAL)
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted and not reader.decrypt(""):
            raise DocumentRefused("DOCUMENT_PROTECTED", "the PDF is protected with a password")
        count = len(reader.pages)
    except DocumentRefused:
        raise
    except Exception:  # noqa: BLE001
        raise DocumentRefused("DOCUMENT_INVALID", "the PDF is damaged and could not be read") from None
    sections, size, unreadable, truncated = [], 0, 0, count > lim.pages
    for n in range(min(count, lim.pages)):
        try:
            body = reader.pages[n].extract_text() or ""
        except Exception:  # noqa: BLE001 - one broken page does not hide the others; it is counted
            unreadable += 1
            continue
        body = re.sub(r"[ \t]+", " ", clean(body)).strip()
        if size + len(body) > lim.chars:
            truncated = True
            break
        size += len(body)
        if len(re.findall(r"\w", body)) >= 3:
            sections.append({"title": f"Page {n + 1}", "text": body})
    if not sections:
        raise DocumentRefused("PDF_WITHOUT_TEXT", f"the {count} page(s) of this PDF are pictures without text (a scan)")
    return {"sections": sections, "truncated": truncated,
            "measured": {"pages": count, "pages_without_text": min(count, lim.pages) - len(sections) - unreadable,
                         "pages_unreadable": unreadable}}


# ---- pictures -------------------------------------------------------------------------------------------------------
def _image(data: bytes, lim: DocumentLimits) -> dict[str, Any]:
    from PIL import Image, ImageStat

    Image.MAX_IMAGE_PIXELS = None  # the size is checked below, before anything is decoded
    try:
        im = Image.open(io.BytesIO(data), formats=("PNG", "JPEG", "WEBP"))
        w, h = im.size
        if w * h > lim.pixels:
            raise DocumentRefused("DOCUMENT_TOO_LARGE", f"the picture has more than {lim.pixels // 1_000_000} million points")
        kind = str(im.format)
        im.draft("RGB", (400, 400))
        small = im.convert("RGB")
        small.thumbnail((200, 200))
    except DocumentRefused:
        raise
    except Exception:  # noqa: BLE001
        raise DocumentRefused("DOCUMENT_INVALID", "the picture is damaged or of another kind than its name says") from None
    few = small.quantize(colors=6)
    pal, total = few.getpalette() or [], small.size[0] * small.size[1]
    colours = [{"colour": "#%02x%02x%02x" % tuple(pal[i * 3:i * 3 + 3]), "share": round(n / total, 3)}
               for n, i in sorted(few.getcolors() or [], reverse=True)[:5]]
    light = ImageStat.Stat(small.convert("L")).mean[0] / 255
    return {"sections": [], "truncated": False,
            "measured": {"width": w, "height": h, "format": kind, "main_colours": colours, "brightness": round(light, 3)}}


# ---- transcripts ----------------------------------------------------------------------------------------------------
_CUE = re.compile(r"^\s*((?:\d{1,2}:)?\d{1,2}:\d{2})[.,]\d{1,3}\s+-->\s+((?:\d{1,2}:)?\d{1,2}:\d{2})[.,]\d{1,3}")


def transcript_sections(body: str, chars: int = 2500) -> list[dict[str, str]]:
    """The spoken lines of an SRT or VTT file, in parts that carry their times."""
    out: list[dict[str, str]] = []
    lines: list[str] = []
    first = last = None
    skip = True  # everything before the first time belongs to the head of the file

    def close() -> None:
        nonlocal lines, first
        if lines:
            out.append({"title": f"{first} to {last}", "text": " ".join(lines)})
        lines, first = [], None

    rows = body.splitlines()
    for i, raw in enumerate(rows):
        if (m := _CUE.match(raw)) is not None:
            if sum(map(len, lines)) > chars:
                close()
            first, last, skip = first or m.group(1), m.group(2), False
            continue
        line = clean(re.sub(r"<v(?:\.[^ >]*)?\s+([^>]+)>", r"\1: ", raw))
        line = re.sub(r"\s+", " ", re.sub(r"<[^>]{0,200}>|\{\\[^}]{0,100}\}", "", line)).strip()
        if raw.startswith(("NOTE", "STYLE", "REGION")):
            skip = True
        if skip or not line or (line.isdigit() and i + 1 < len(rows) and _CUE.match(rows[i + 1])):
            continue
        if not lines or lines[-1] != line:  # rolling captions repeat the line before
            lines.append(line)
    close()
    return out


# ---- the separate process ---------------------------------------------------------------------------------------------
_READ = {"pdf": _pdf, "xlsx": _xlsx, "pptx": _pptx, "image": _image}
_BOOT = ("import importlib.util, sys\n"
         "sys.path[:0] = sys.argv[2:]\n"
         "spec = importlib.util.spec_from_file_location('bn_document_child', sys.argv[1])\n"
         "m = importlib.util.module_from_spec(spec); sys.modules['bn_document_child'] = m\n"
         "spec.loader.exec_module(m); m._child_main()\n")


def _child_main() -> None:
    head = json.loads(sys.stdin.buffer.readline().decode("utf-8"))
    lim = DocumentLimits(**head["limits"])
    if os.name == "posix":  # pragma: no cover - runs in the child
        import resource

        mem, cpu = lim.memory_mb * 1024 * 1024, max(1, int(lim.timeout_s) + 1)
        resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
        resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
    try:
        out = {"ok": True, **_READ[head["kind"]](sys.stdin.buffer.read(), lim)}
    except DocumentRefused as e:
        out = {"ok": False, "code": e.code, "message": e.message}
    except (MemoryError, RecursionError):
        out = {"ok": False, "code": "DOCUMENT_TOO_LARGE", "message": "the file needs more memory than a document may use"}
    sys.stdout.buffer.write(json.dumps(out).encode("utf-8"))
    sys.stdout.flush()


def read(kind: str, data: bytes, lim: DocumentLimits = DocumentLimits(), *, isolation: str = "subprocess") -> dict[str, Any]:
    """``{"sections": [{"title", "text"}], "measured": {...}, "truncated": bool}`` or ``DocumentRefused``."""
    if kind not in _READ:
        raise ValueError("unknown kind of document")
    if len(data) > lim.max_bytes:
        raise DocumentRefused("DOCUMENT_TOO_LARGE", f"the file is larger than {lim.max_bytes // (1024 * 1024)} MB")
    if isolation == "inline":
        return _READ[kind](data, lim)
    import site
    import sysconfig

    paths = sorted({sysconfig.get_paths()["purelib"], sysconfig.get_paths()["platlib"], *site.getsitepackages()})
    env = {"SYSTEMROOT": os.environ["SYSTEMROOT"]} if os.name == "nt" and "SYSTEMROOT" in os.environ else {}
    head = json.dumps({"kind": kind, "limits": asdict(lim)}).encode("utf-8") + b"\n"
    try:
        r = subprocess.run([sys.executable, "-I", "-S", "-c", _BOOT, os.path.abspath(__file__), *paths], input=head + data,
                           capture_output=True, timeout=lim.timeout_s, env=env, check=False)
    except subprocess.TimeoutExpired:
        raise DocumentRefused("DOCUMENT_TOO_SLOW", f"reading the file took longer than {lim.timeout_s:g} seconds") from None
    if r.returncode != 0 or not r.stdout:
        raise DocumentRefused("READER_STOPPED", "the file made the reader stop; it was not taken in")
    out = json.loads(r.stdout.decode("utf-8"))
    if not out.pop("ok"):
        raise DocumentRefused(out["code"], out["message"])
    return out


__all__ = ["DocumentLimits", "DocumentRefused", "check_archive", "clean", "read", "table_sections", "transcript_sections"]
