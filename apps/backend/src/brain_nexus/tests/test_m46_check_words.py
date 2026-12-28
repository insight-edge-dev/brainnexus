"""Mission 46: what the checks of a piece found is told in words, the tags of a piece are shown, and no joining word is a tag (no DB)."""

from __future__ import annotations

import json
import re
import uuid
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from brain_nexus.agents.central_brain import skills_video as v
from brain_nexus.core.check_words import detail, quality, said
from brain_nexus.core.content_items import ContentCenter
from brain_nexus.tests.test_cb_video_skills import _rt, _script

RAW = re.compile(r"[{}\[\]]|\(s\)|\b[A-Z]-[A-Z]{3,}|SANDBOX|PENDING_OWNER|\bms\b")


@pytest.mark.parametrize(("raw", "plain"), [
    ("V-REPETITION:still: the picture stands still (ms): {'u03a': 1800, 'u04a': 3200}", "the picture stands still: in 2 places, up to 3.2 s"),
    ("the picture stands still (ms): {'u03a': 1800, 'u0", "the picture stands still: in 1 place, up to 1.8 s"),
    ("not named: ['cover', 'voice']", "not named: cover, voice"),
    ("not named: []", "not named: none"),
    ("1 tag(s) and 3 tag(s)", "1 tag and 3 tags"),
    ("The price list is from March 2026: ask for a new one.", "The price list is from March 2026: ask for a new one."),
])
def test_a_finding_is_a_sentence(raw, plain):
    assert said(raw) == plain and said(plain) == plain


@pytest.mark.parametrize(("key", "raw", "present", "ok", "plain"), [
    ("video", "1080x1920 42500 ms; needs 9:16, 15000..60000 ms", True, True, "1080 × 1920, 42.5 s; needs 9:16 and 15 to 60 s"),
    ("design_quality", "quality 86/100", True, True, "86 of 100 points"),
    ("design_quality", "quality 60/100; held: V-REPETITION:still: one picture twice", True, False, "60 of 100 points; must be solved: one picture twice"),
    ("design_quality", "quality 98.0/100; held: TOPIC_NOT_COVERED: no approved knowledge in this script is about \"bread\"", True, False,
     "98 of 100 points; must be solved: no approved knowledge in this script is about \"bread\""),
    ("design_quality", "quality 97.5/100", True, True, "97.5 of 100 points"),
    ("render_qa", "anything", True, False, "The parts were put together, but the check of the finished file found a fault."),
    ("metadata", "no metadata produced", False, False, "not written yet"),
])
def test_a_check_of_the_files_says_what_it_measured(key, raw, present, ok, plain):
    assert detail(key, raw, present=present, ok=ok) == plain and not RAW.search(plain)


def test_only_the_words_change_never_a_result():
    q = {"evaluation_reason": "advisory scores of the sandbox", "note": "x", "scores": {"hook": 4},
         "checks": [{"key": "metadata", "present": False, "ok": False, "detail": "no metadata produced"}], "holds": [{"status": "HELD", "reason": "2 cue(s)"}]}
    before = json.dumps(q)
    got = quality(q)
    assert json.dumps(q) == before  # the record is not touched
    assert (got["scores"], got["checks"][0]["ok"], got["holds"][0]["status"]) == ({"hook": 4}, False, "HELD")
    assert quality({**q, "evaluation_reason": None, "checks": [], "holds": []})["evaluation_reason"] is None


def _tags(topic: str, *keywords: str) -> tuple[str, ...]:
    beats = _script().output.beats
    return v.youtube_metadata(_rt("C027"), v.MetadataInput(
        title=topic, topic=topic, keywords=keywords, beats=beats, financial=True, format_limit_chars=5000, max_rounds=2,
        assets=dict.fromkeys(v.ASSET_KEYS, "a" * 64))).output.hashtags


def test_a_word_that_only_joins_is_no_tag():
    assert _tags("Risk per trade for forex beginners", "per", "risk") == ("#risk", "#trade", "#forex")
    assert _tags("What happens between two trades") == ("#happens", "#two", "#trades")
    assert _tags("Before and after") == ("#before", "#after")  # nothing else is left: a piece without a tag would be held
    assert not {"risk", "forex", "trade", "gold", "leverage"} & v.JOINING


class _Rows:
    """One stored run; the only thing the script of a piece reads."""

    def __init__(self, tags_key: str) -> None:
        self.row = {"result": {"title": "T", "payload": "words"}, "spec_workflow_id": "W09",
                    "steps": [{"capability_id": "C027", "output": {"title": "T", tags_key: ["#risk", "#trade"]}}]}

    @contextmanager
    def scoped(self, _tenant):
        yield self

    def execute(self, *_a):
        return self

    def mappings(self):
        return self

    def first(self):
        return self.row


@pytest.mark.parametrize("key", ["hashtags", "tags"])
def test_the_tags_of_a_piece_are_shown_and_a_real_piece_shows_none_of_the_draft(key):
    center = SimpleNamespace(db=_Rows(key), _link=lambda _real: None)
    state = {"run": {"execution_id": str(uuid.uuid4())}}
    assert ContentCenter._script(center, "t", state)["tags"] == ["#risk", "#trade"]
    real = {"title": "R", "sha256": "b" * 64, "post_text": "The words that go out."}
    assert ContentCenter._script(center, "t", {**state, "script": real})["tags"] == []  # it is published without tags
