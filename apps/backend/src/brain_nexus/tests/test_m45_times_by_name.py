"""Mission 45: the pages read every field whose name ends in "_at" or "_until" as one time and refuse an answer in which it is
something else (apps/frontend/src/contracts/validate.ts). So no field of the contract may have such a name and not be a time."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

CONTRACT = Path(__file__).resolve().parents[5] / "packages" / "contracts" / "openapi.json"
# What may stand before "_at", besides the words in "-ed": "sent_at" is a time, "looks_at" is not.
OF_TIME = frozenset(
    "access active activity again analysis attempt back backup built ceilings change collection consent data done due effective end ends evidence expires first from frozen given"
    " heartbeat held item kept known last login look made next oldest out paid read record refresh renews restore retry run seen sent set start starts"
    " success taken try use version waiting withdrawn written in".split())


def no_times(schemas: dict) -> list[str]:
    """The fields that are named like a time and are none."""
    out = []
    for name, s in schemas.items():
        for field, v in (s.get("properties") or {}).items():
            if not field.endswith(("_at", "_until")):
                continue
            word = field.rsplit("_", 1)[0].rsplit("_", 1)[-1]
            text = all(x.get("type") == "null" or x.get("type") == "string" and x.get("format") in (None, "date-time") for x in v.get("anyOf", [v]))
            if not text or field.endswith("_at") and word not in OF_TIME and not word.endswith("ed"):
                out.append(f"{name}.{field}")
    return out


def test_every_field_named_like_a_time_is_one():
    found = no_times(json.loads(CONTRACT.read_text(encoding="utf-8"))["components"]["schemas"])
    assert not found, f"The pages would refuse these answers. Give the field another name; if it is a time, add its word to OF_TIME: {found}"


@pytest.mark.parametrize("field,schema,refused", [
    ("looks_at", {"type": "string"}, True), ("fetched_at", {"anyOf": [{"type": "object"}, {"type": "null"}]}, True),
    ("ends_at", {"type": "string", "format": "date"}, True), ("valid_until", {"type": "integer"}, True),
    ("fetched_at", {"anyOf": [{"type": "string"}, {"type": "null"}]}, False), ("sent_at", {"type": "string", "format": "date-time"}, False)])
def test_a_name_that_is_no_time_is_refused(field, schema, refused):
    assert bool(no_times({"X": {"properties": {field: schema}}})) is refused
