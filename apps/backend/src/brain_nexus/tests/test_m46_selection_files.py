"""Mission 46: the selection file itself (no database). What is written can be read; everything else is refused with a code and a sentence."""

from __future__ import annotations

import json

import pytest

from brain_nexus.core import selection_files as F
from brain_nexus.core.content_items import ContentError
from brain_nexus.core.selection_costs import difference, rupees

CHOICE = {"plan": "m46-plan", "pay_every": "month", "extras": [{"extra": "more", "count": 2}],
          "brands": [{"brand": None, "pieces": [{"channel": "whatsapp", "format": "static", "pieces_per_month": 4}]}]}
PRICES = {"plan_terms_version": 3, "credit_price_version": 7}


def made(total: int | None = 120_000) -> tuple[F.Content, str]:
    return F.write("m46-client", F.SelectionChoice.model_validate(CHOICE), PRICES, total)


def again(doc: dict) -> str:
    """Somebody changed the content and wrote a fitting checksum."""
    return json.dumps({**doc, "checksum": F.checksum(doc["content"])})


def refused(raw: str, code: str) -> ContentError:
    with pytest.raises(ContentError) as e:
        F.read(raw)
    assert e.value.code == code, (e.value.code, e.value.message)
    assert e.value.message.endswith(".")
    return e.value


def test_what_is_written_is_read_again_also_in_another_order():
    c, raw = made()
    got, sha = F.read(raw)
    assert got == c and got.choice.model_dump() == CHOICE and got.prices.model_dump() == PRICES and got.costs.total_paisa == 120_000
    doc = json.loads(raw)
    assert set(doc) == {"format", "version", "content", "checksum"} and doc["checksum"] == sha
    assert set(doc["content"]) == {"file_id", "client", "made_at", "choice", "prices", "costs"}  # no name, address, key or free text
    turned = {k: doc[k] for k in reversed(doc)} | {"content": {k: doc["content"][k] for k in reversed(doc["content"])}}
    assert F.read("\ufeff" + json.dumps(turned)) == (c, sha)
    assert F.read(made(None)[1])[0].costs.total_paisa is None  # not known stays not known
    assert made()[0].file_id != c.file_id


@pytest.mark.parametrize("raw", ["", "hello", "[]", "null", '{"format": NaN}', "[" * 50_000, '{"format": "a", "format": "b"}', "\ud800", '{"x": "\\ud800"}', "1" * 5_000])
def test_what_is_no_file_cannot_be_read(raw):
    refused(raw, "FILE_NOT_READABLE")


def test_too_large_is_counted_in_bytes():
    assert refused("ह" * (F.MAX_BYTES // 3 + 1), "FILE_TOO_LARGE").status == 413


def test_another_format_or_version():
    doc = json.loads(made()[1])
    for fmt in ("something-else", None, 1):
        refused(again({**doc, "format": fmt}), "FILE_WRONG_FORMAT")
    for v in (2, 0, "1", True, 1.0, None):
        refused(again({**doc, "version": v}), "FILE_WRONG_VERSION")


def test_a_changed_content_does_not_fit_its_checksum():
    doc = json.loads(made()[1])
    doc["content"]["costs"]["total_paisa"] = 1
    refused(json.dumps(doc), "FILE_CHANGED")
    refused(json.dumps({**json.loads(made()[1]), "checksum": None}), "FILE_CHANGED")


@pytest.mark.parametrize("change", [
    lambda c: c.pop("client"), lambda c: c.update(note="call me"), lambda c: c.update(made_at="2026-02-31T10:00:00Z"),
    lambda c: c.update(made_at="yesterday"), lambda c: c.update(file_id="1"), lambda c: c["choice"].update(plan="a b"),
    lambda c: c["choice"].update(pay_every="day"), lambda c: c["choice"]["extras"][0].update(count="2"),
    lambda c: c["choice"]["extras"][0].update(count=1.5), lambda c: c["choice"]["extras"][0].update(count=True),
    lambda c: c["choice"]["brands"][0].update(name="A Person"), lambda c: c["costs"].update(total_paisa=-1),
    lambda c: c["costs"].update(currency="USD"), lambda c: c["prices"].update(credit_price_version=0)])
def test_a_field_that_is_missing_wrong_or_not_known(change):
    doc = json.loads(made()[1])
    change(doc["content"])
    refused(again(doc), "FILE_NOT_READABLE")
    refused(again({**doc, "more": 1}), "FILE_NOT_READABLE")


def test_a_difference_is_said_in_plain_words():
    now = {**PRICES, "total_paisa": 150_000}
    assert difference(150_000, PRICES, now) == []
    assert difference(120_000, {**PRICES, "plan_terms_version": 2}, now) == [
        "The file says ₹1,200.00. With the prices stored today it is ₹1,500.00: ₹300.00 more.", "Changed since the file was made: the terms of the plan."]
    assert "figure in the file is wrong" in difference(200_000, PRICES, now)[1] and "500.00 less" in difference(200_000, PRICES, now)[0]
    assert difference(1, PRICES, {**now, "total_paisa": None})[0].endswith("Today the costs cannot be calculated.")
    assert difference(None, PRICES, now)[0] == "When the file was made, the costs could not be calculated. Today they are ₹1,500.00."
    assert [rupees(x) for x in (0, 5, 99_999, 12_345_678_90)] == ["₹0.00", "₹0.05", "₹999.99", "₹1,23,45,678.90"]
