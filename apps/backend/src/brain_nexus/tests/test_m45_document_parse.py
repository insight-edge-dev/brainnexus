"""Mission 45: reading supplied files (no database). Real small files; the hostile ones are refused with a reason."""

from __future__ import annotations

import datetime

import pytest

from brain_nexus.connectors import document_parse as dp
from brain_nexus.core.clients import ClientError
from brain_nexus.memory.feed_work import Failed, read_text
from brain_nexus.memory.library import FILES, REMEDY, file_type, remedy
from brain_nexus.tests import m45_files as F


def _read(ext: str, data: bytes, **kw):
    kind, media, _ = FILES[ext]
    return read_text(media, data, kw.pop("title", "Handbook"), kw.pop("description", None), kind, isolation=kw.pop("isolation", "inline"))


def test_a_pdf_is_read_page_by_page_in_its_own_process():
    got = _read("pdf", F.pdf("Feed the sourdough starter twice a day.", "", "Bake at 230 degrees."), isolation="subprocess")
    assert [t for t, _ in got.sections] == ["Page 1", "Page 3"] and "starter twice" in got.sections[0][1]
    assert got.measured == {"pages": 3, "pages_without_text": 1, "pages_unreadable": 0} and got.truncated is False


def test_a_scan_says_that_it_holds_no_text():
    with pytest.raises(Failed) as e:
        _read("pdf", F.pdf("", ""), isolation="subprocess")
    assert e.value.code == "PDF_WITHOUT_TEXT" and "OCR" in remedy(e.value.code)


def test_a_workbook_gives_rows_that_are_understood_alone_and_leaves_hidden_sheets_out():
    data = F.xlsx([["Product", "Price", "Since"], ["Rye bread", 4.5, datetime.date(2026, 1, 2)], ["Bun", 1, None]], hidden=[["secret margin", 60]])
    got = _read("xlsx", data, isolation="subprocess")
    assert got.sections == [("Sheet Prices", "Product: Rye bread; Price: 4.5; Since: 2026-01-02\nProduct: Bun; Price: 1")]
    assert got.measured["hidden_sheets_left_out"] == 1 and "margin" not in str(got.sections)


def test_a_presentation_gives_slides_with_their_notes_and_follows_no_link():
    got = _read("pptx", F.pptx(("Our promise", "Fresh every morning", "say this slowly"), ("", "", ""), ("Offer", "Two for one", "")), isolation="subprocess")
    assert [t for t, _ in got.sections] == ["Slide 1: Our promise", "Slide 3: Offer"]
    assert got.sections[0][1].endswith("Speaker notes: say this slowly") and got.measured == {"slides": 3, "slides_without_text": 1}


def test_word_text_table_and_transcripts():
    assert _read("docx", F.docx("Opening hours", "We open at six.")).sections == [("Handbook", "Opening hours\n\nWe open at six.")]
    assert _read("csv", b"\xef\xbb\xbfname,city\nAda,Pune\n").sections == [("Handbook", "name: Ada; city: Pune")]
    assert _read("srt", F.SRT).sections == [("Handbook, 00:00:01 to 00:00:09", "Welcome to the bakery course. Feed the starter twice a day.")]
    assert _read("vtt", F.VTT).sections[0][1] == "Asha: We bake at 230 degrees. We bake at 230 degrees."
    assert _read("txt", "Grüße aus Köln".encode()).sections == [("Handbook", "Grüße aus Köln")]
    assert [t for t, _ in _read("md", b"# One\ntext a\n\n# Two\ntext b").sections] == ["One", "Two"]


def test_a_picture_carries_the_words_of_a_person_and_measured_values_only():
    got = _read("png", F.png("#1188cc"), description="The new shop window at night.", isolation="subprocess")
    assert got.sections[0][1].startswith("The new shop window at night.\n\nMeasured: 320 x 180 points")
    assert got.measured["main_colours"][0]["share"] == 1.0 and got.measured["format"] == "PNG"


BOMB = F.archive({"word/document.xml": b"0" * (30 * 1024 * 1024)})


@pytest.mark.parametrize("ext,data,code", [
    ("docx", BOMB, "ARCHIVE_TOO_LARGE"),
    ("docx", F.docx("a", more={"../../outside.txt": "x"}), "ARCHIVE_PATH_REFUSED"),
    ("pptx", F.pptx(("a", "b", ""), more={"/etc/passwd": "x"}), "ARCHIVE_PATH_REFUSED"),
    ("xlsx", F.archive({"C:\\x\\y": "x"}), "ARCHIVE_PATH_REFUSED"),
    ("xlsx", F.archive({"xl/vbaProject.bin": "x"}), "MACROS_REFUSED"),
    ("docx", F.archive({f"p{i}": "" for i in range(3100)}), "ARCHIVE_TOO_LARGE"),
    ("docx", F.docx("&x;", head='<!DOCTYPE d [<!ENTITY x "boom">]>'), "DTD_REFUSED"),
    ("pptx", b"not an archive", "DOCUMENT_INVALID"), ("xlsx", F.archive({"a": "b"}), "DOCUMENT_INVALID"),
    ("pdf", b"plain text", "DOCUMENT_INVALID"), ("pdf", b"%PDF-1.4\ngarbage", "DOCUMENT_INVALID"),
    ("png", b"\x89PNG broken", "DOCUMENT_INVALID"), ("txt", b"   \n ", "DOCUMENT_EMPTY"), ("srt", b"", "DOCUMENT_EMPTY")])
def test_a_hostile_or_broken_file_is_refused_with_a_reason_and_what_to_do(ext, data, code):
    with pytest.raises(Failed) as e:
        _read(ext, data)
    assert e.value.code == code and code in REMEDY


def test_the_reader_is_stopped_when_it_takes_too_long():
    with pytest.raises(dp.DocumentRefused) as e:
        dp.read("pdf", F.pdf("a"), dp.DocumentLimits(timeout_s=0.01))
    assert e.value.code == "DOCUMENT_TOO_SLOW"


@pytest.mark.parametrize("name,help_text", [("old.doc", ".docx"), ("macro.xlsm", "without macros"), ("all.zip", "one by one"),
                                            ("talk.mp4", "transcript"), ("run.exe", "possible are"), ("noname", "possible are")])
def test_other_types_are_refused_by_name_with_the_way_out(name, help_text):
    with pytest.raises(ClientError) as e:
        file_type(name)
    assert e.value.code == "FILE_TYPE_NOT_SUPPORTED" and help_text in e.value.message


def test_a_file_name_never_carries_a_path():
    assert file_type("..\\..\\windows\\price list.PDF")[0] == "price list.PDF"
