"""What the pages say about a piece that stopped: words, no code; the stored reason stays as it is."""

from __future__ import annotations

import re

import pytest

from brain_nexus.core.content_items import Facts, derive
from brain_nexus.core.plain_reasons import plain
from brain_nexus.workflows.automation.store import EXPLAIN


@pytest.mark.parametrize("code", sorted(EXPLAIN))
def test_no_code_of_an_automation_reaches_a_page(code):
    for state in ("held", "failed", "cancelled"):
        status, stored, action = derive(Facts(automation_status=state, automation_error=code))
        assert stored.startswith(f"{code}: ")  # the record keeps it
        said, nxt = plain(status, stored, action)
        assert said and not re.search(r"\b[A-Z]+_[A-Z_]+\b", said), said
        assert "resolves the hold" not in (nxt or "") and "regenerate" not in (nxt or "")


def test_a_held_stage_says_what_to_do():
    f = Facts(has_run=True, exec_status="HELD", stages=((4, "script", "HELD", "HELD: claim cl-1 unsupported"),))
    said, nxt = plain(*derive(f))
    assert said == "A statement in the text has no approved source." and nxt.startswith("add an approved source")
    assert plain("revision_required", "the opening is too long", "regenerate a new version") == ("The opening is too long", "ask for a new version")
