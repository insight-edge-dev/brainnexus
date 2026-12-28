"""What the pages say about a piece that stopped: words, no code; the stored reason stays as it is."""

from __future__ import annotations

import json
import re
from types import SimpleNamespace

import pytest

from brain_nexus.core.content_items import ContentCenter, Facts, _norm_stages, derive
from brain_nexus.core.content_lifecycle import phases
from brain_nexus.core.plain_reasons import for_client, lifecycle_for_client, plain, stages_for_client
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


RAW = "HTTP 409 (expected (202,)) ILLEGAL_TRANSITION: brief is DRAFT"


def test_a_client_reads_in_words_what_stopped_a_piece_and_what_comes_next():
    """The list, the versions, every step and the way of a piece. The platform's people keep the text of the run."""
    stages = _norm_stages([{"index": 4, "key": "script", "name": "Script", "status": "HELD", "reason": RAW,
                            "error": {"code": "ILLEGAL_TRANSITION", "message": RAW, "recovery": "ILLEGAL_TRANSITION: again"}}])
    facts = Facts(has_run=True, exec_status="HELD", stages=((4, "script", "HELD", RAW),))
    status, reason, action = derive(facts)
    said, nxt = plain(status, reason, action)
    item = {"status_reason": reason, "reason_text": said, "required_action": action, "next_step": nxt,
            "versions": [{"status_reason": reason, "reason_text": said}]}
    told = stages_for_client(stages)
    version = SimpleNamespace(arun=None)
    seen = [for_client(item), ContentCenter._timeline(told, {}, version, numbered=False), ContentCenter._quality(told, {}),
            lifecycle_for_client(phases(facts, told, requested_at=None, requested_by=None))]
    for part in seen:
        words = json.dumps(part)
        assert "The plan of this piece was not approved" in words
        assert not re.search(r"HTTP \d|ILLEGAL_TRANSITION|DRAFT|\[4\]", words), words
    assert seen[0]["required_action"] == nxt == "approve the plan, then ask for a new version"
    assert RAW in json.dumps(ContentCenter._timeline(stages, {}, version))
    assert [s["reason"] for s in stages if s["reason"]] == [RAW]  # the record is as it was
