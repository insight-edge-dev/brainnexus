"""Mission 45 (T23): which parts of a real piece are held because a provider is away. Pure, no database."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from brain_nexus.media import provider_hold as ph


def item(role, status, reason="", unit=None, provider="elevenlabs"):
    return {"need_id": f"{role}:{unit}", "role": role, "unit_id": unit, "status": status, "reason": reason, "provider_id": provider,
            "required": True}


def row(items=(), *, status="HELD", mode="real", s6=None):
    return {"status": status, "tenant_id": "t", "brand_id": "b", "execution_id": "e", "updated_at": datetime.now(timezone.utc),
            "objective": {"ai_mode": mode, "brand_id": "b", "pipeline": "shorts", "topic": "Risk", "language": "en",
                          "studio": {"selection_id": "0" * 36, "category": "finance"}},
            "result": {"state": {"script": {"title": "x"}} if items else {}, "stages": [
                {"index": 6, **(s6 or {"status": "PASS", "evidence": {}})},
                {"index": 14, "status": "BLOCKED", "evidence": {"real_media": {"items": list(items)}}}]}}


MADE = item("artwork", "READY", unit="u1", provider="openai")


def test_the_parts_that_are_missing_and_those_that_are_kept():
    got = ph.read(row([MADE, item("narration", "FAILED", "RETRIES_EXHAUSTED", "u1"), item("narration", "NOT_SENT", "STOPPED: x", "u2")]))
    assert (got["provider_id"], got["code"]) == ("elevenlabs", "RETRIES_EXHAUSTED")
    assert [(h["part"], h["because"]) for h in got["held"]] == [("voice", "unavailable"), ("voice", "not_ordered")]
    assert got["kept"] == [{"part": "script", "count": 1}, {"part": "picture", "count": 1}]
    assert [e.key for e in ph._others(got)] == ["heygen"]


@pytest.mark.parametrize("reason", ["PROVIDER_FAILED", "UNCERTAIN", "CLIENT_BUDGET_USED_UP", "AI_DISCLOSURE_MISSING", ""])
def test_another_reason_is_not_called_an_outage(reason):
    assert ph.read(row([item("narration", "FAILED", reason)])) is None


def test_a_simulated_and_a_finished_run_have_no_hold():
    down = [item("narration", "FAILED", "CIRCUIT_OPEN")]
    assert ph.read(row(down, mode="mock")) is None and ph.read(row(down, status="AWAITING_APPROVAL")) is None


def test_the_script_can_be_the_missing_part_and_our_own_rules_are_the_second_writer():
    s6 = {"status": "HELD", "evidence": {"provider_id": "openai", "model_task": {"attempts": [{"detail": "server_error: 503"}]}}}
    got = ph.read(row(s6=s6))
    assert got["held"] == [{"part": "script", "unit_id": None, "provider_id": "openai", "because": "unavailable"}]
    assert got["kept"] == [] and [e.key for e in ph._others(got)] == ["own_script"]
    r = row(s6=s6)
    r["objective"] |= {"text_only": True}  # words only: no settings of its own, and nothing to pay without the model
    assert ph._others(ph.read(r)) == [] and ph.piece(r)["text_only"] is True


def test_the_people_of_a_voice_that_is_paid_for_stay(monkeypatch):
    from brain_nexus.media import studio_choice

    s = {"selection_id": "7" * 36, "status": "OVERRIDDEN", "simulated": False}
    monkeypatch.setattr(studio_choice, "selection_of", lambda *_a: s)
    paid, down = item("narration", "READY", unit="u1"), item("narration", "FAILED", "CIRCUIT_OPEN", "u2")
    assert ph.people_of(None, row([paid, down])) == ph.people_of(None, row([paid, item("presenter", "FAILED", "PROVIDER_FAILED")])) == "7" * 36
    # nothing of a voice or a clip is paid for, it is no real piece, or it is finished: the choice is free
    for free in (row([MADE, down]), row([paid, down], mode="mock"), row([paid], status="AWAITING_APPROVAL")):
        assert ph.people_of(None, free) is None
    for other in ({"simulated": True}, {"status": "PROPOSED"}):
        monkeypatch.setattr(studio_choice, "selection_of", lambda *_a, other=other: {**s, **other})
        assert ph.people_of(None, row([paid, down])) is None


def test_the_new_piece_is_the_same_one_and_another_engine_drops_the_old_choice():
    r = row([MADE])
    assert ph.piece(r)["studio"]["selection_id"] and "ai_mode" not in ph.piece(r)
    other = ph.piece(r, "heygen", "narration")
    assert other["studio"] == {"category": "finance", "preferences": {"narration": "heygen"}} and other["topic"] == "Risk"
