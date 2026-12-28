"""Mission 45: small real files for the tests of the library, made here so that no binary file is in the repository."""

from __future__ import annotations

import io
import zipfile

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"


def pdf(*pages: str) -> bytes:
    """A valid PDF; an empty string is a page without text."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>",
            f"<< /Type /Pages /Count {len(pages)} /Kids [{' '.join(f'{4 + i * 2} 0 R' for i in range(len(pages)))}] >>",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i, body in enumerate(pages):
        lines = "".join(f"({x}) Tj 0 -16 Td " for x in body.replace("(", "\\(").replace(")", "\\)").split("\n")) if body else ""
        stream = f"BT /F1 12 Tf 50 750 Td {lines}ET" if body else "0 0 100 100 re f"
        objs += [f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents {5 + i * 2} 0 R >>",
                 f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream"]
    out, at = b"%PDF-1.4\n", []
    for n, o in enumerate(objs, 1):
        at.append(len(out))
        out += f"{n} 0 obj\n{o}\nendobj\n".encode("latin-1")
    start = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{x:010d} 00000 n \n".encode() for x in at)
    return out + f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode()


def archive(parts: dict[str, str | bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, body in parts.items():
            z.writestr(name, body)
    return buf.getvalue()


def pptx(*slides: tuple[str, str, str], more: dict[str, str | bytes] | None = None) -> bytes:
    """Slides as (title, text, notes)."""
    parts: dict[str, str | bytes] = {
        "ppt/presentation.xml": f'<p:presentation xmlns:p="{P}" xmlns:r="{R}"><p:sldIdLst>'
                                + "".join(f'<p:sldId id="{256 + i}" r:id="rId{i + 1}"/>' for i in range(len(slides))) + "</p:sldIdLst></p:presentation>",
        "ppt/_rels/presentation.xml.rels": f'<Relationships xmlns="{REL}">' + "".join(
            f'<Relationship Id="rId{i + 1}" Type="{R}/slide" Target="slides/slide{i + 1}.xml"/>' for i in range(len(slides)))
        + f'<Relationship Id="rIdX" Type="{R}/hyperlink" Target="https://outside.example.org/x" TargetMode="External"/></Relationships>'}
    for i, (title, body, notes) in enumerate(slides, 1):
        text = "".join(f"<a:p><a:r><a:t>{x}</a:t></a:r></a:p>" for x in (title, body) if x)
        parts[f"ppt/slides/slide{i}.xml"] = f'<p:sld xmlns:p="{P}" xmlns:a="{A}"><p:txBody>{text}</p:txBody></p:sld>'
        if notes:
            parts[f"ppt/slides/_rels/slide{i}.xml.rels"] = (f'<Relationships xmlns="{REL}"><Relationship Id="rId1" Type="{R}/notesSlide"'
                                                            f' Target="../notesSlides/notesSlide{i}.xml"/></Relationships>')
            parts[f"ppt/notesSlides/notesSlide{i}.xml"] = (f'<p:notes xmlns:p="{P}" xmlns:a="{A}"><a:p><a:r><a:t>{notes}</a:t></a:r></a:p></p:notes>')
    return archive({**parts, **(more or {})})


def docx(*paras: str, more: dict[str, str | bytes] | None = None, head: str = "") -> bytes:
    body = "".join(f"<w:p><w:r><w:t>{x}</w:t></w:r></w:p>" for x in paras)
    return archive({"word/document.xml": f'{head}<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>', **(more or {})})


def xlsx(rows: list[list], sheet: str = "Prices", hidden: list[list] | None = None) -> bytes:
    from openpyxl import Workbook

    b = Workbook()
    b.active.title = sheet
    for r in rows:
        b.active.append(r)
    if hidden:
        h = b.create_sheet("Internal")
        h.sheet_state = "hidden"
        for r in hidden:
            h.append(r)
    out = io.BytesIO()
    b.save(out)
    return out.getvalue()


def png(colour: str = "#1188cc", size: tuple[int, int] = (320, 180)) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "PNG")
    return out.getvalue()


SRT = b"""1
00:00:01,000 --> 00:00:04,000
Welcome to the bakery course.

2
00:00:04,000 --> 00:00:09,500
<i>Feed the starter</i> twice a day.
"""
VTT = b"""WEBVTT
Kind: captions

NOTE internal remark

00:01.000 --> 00:04.000
<v Asha>We bake at 230 degrees.

00:04.000 --> 00:06.000
We bake at 230 degrees.
"""
