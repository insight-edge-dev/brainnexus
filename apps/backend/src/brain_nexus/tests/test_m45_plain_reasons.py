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


@pytest.mark.parametrize(("note", "said"), [
    ("W02 AWAITING_APPROVAL, W03 HELD (NO_CANDIDATE_SIGNAL) (synthetic records); research plan 3 question(s) (mock, advisory); 5 opportunity(ies), mock output (advisory)",
     "3 questions for the research were planned. 5 ideas for subjects were found."),
    ("Selected 'Storing bread': 'Storing bread' scored 0.4 from client knowledge (relevance 0.1; freshness 1.0); 3 advisory idea(s)", "Subject chosen: Storing bread."),
    ("10 claim(s) mapped {'SUPPORTED': 8, 'UNSUPPORTED': 2} by deterministic code; SUPPORTED means approved evidence found, never independently verified; human approval still required",
     "8 of 10 statements have an approved note behind them. That is a match with a note, not a proof that it is true. A person still has to approve it."),
    ("Script written by some-model-1 from 3 approved fact(s): 3 points; every claim UNVERIFIED until a person has read it",
     "An AI service wrote the text from 3 approved facts. A person has to read every statement."),
    ("An independent approver decides via POST /sandbox/v1/approvals/ef976593/decision (the requester is refused SELF_APPROVAL)", "Another person has to approve this piece."),
    ("Needs full from an earlier stage; Needs full from an earlier stage", "An earlier step gave no result, so this one could not work."),
    ("NEW_CODE: something (w_x)", "This step left technical notes only. The platform's people can read them."),
    ("The words were changed by a person; the files stay", "The words were changed by a person; the files stay"),  # a sentence stays as it was written
    ("4 pillar(s) suggested; " + "the brand has no approved content strategy; " * 6 + "its last words are cu", "4 main themes were suggested. The brand has no approved content strategy yet."),
])
def test_the_notes_of_a_step_are_sentences_for_a_client(note, said):
    """Found in the running application: a client's timeline showed numbers of our parts, states in capitals and names of engines."""
    stages = _norm_stages([{"index": 1, "key": "research", "name": "Research", "status": "PASS", "reason": note}])
    assert next(s["reason"] for s in stages_for_client(stages) if s["reason"]) == said
    assert next(s["reason"] for s in stages if s["reason"]) == note  # the record, and what the platform reads, stays


def test_the_page_of_a_run_says_to_the_client_why_a_step_stopped_without_codes():
    from brain_nexus.workflows import execution_graph as eg
    from brain_nexus.workflows.executions import in_words

    stored = "HTTP 409 (expected (202,)) ILLEGAL_TRANSITION: entry is DRAFTING; drafting needs PLANNED or REJECTED (approve the portfolio first)"
    sentence = "Not run: an earlier step stopped before it delivered what this step needs."
    g = eg.Graph()
    failed = eg.Node("planning", "Central Brain planning", "agent", "failed", reason=stored)
    failed.detail = {"recovery": "Start a new run", "stages": [{"id": "s", "label": "Brief", "state": "failed", "reason": stored}]}
    g.nodes += [failed, eg.Node("script", "Script", "agent", "skipped", reason=sentence), eg.Node("done", "Research", "agent", "completed")]
    g.mark("2026-12-25T22:21:00Z", "planning", "failed", stored)
    in_words(g)
    plainly = "The plan of this piece was not approved when the work on it began."
    assert [n.reason for n in g.nodes] == [plainly, sentence, None]
    assert failed.detail["stages"][0]["reason"] == plainly and g.timeline[0]["text"] == plainly
    assert failed.detail["recovery"] == "Remove the cause, then start again."
