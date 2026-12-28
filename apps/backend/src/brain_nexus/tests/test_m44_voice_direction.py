"""Pace, delivery and pronunciations of a voice (Mission 44, no database): what changes in an order, what does not, and what
a speech model cannot do."""

from __future__ import annotations

import pytest

from brain_nexus.connectors import speech_models as sm
from brain_nexus.connectors.adapters import elevenlabs_adapter as el
from brain_nexus.core.clients import ClientError
from brain_nexus.media import voice_direction as vd
from brain_nexus.media import voice_tasks as vo

SAY = (vd.Say(written="SIP", spoken="S I P"), vd.Say(written="Nifty", spoken="Niff-tee"), vd.Say(written="एसआईपी", spoken="एस आई पी"),
       vd.Say(written="S I", spoken="never again"))


def order(monkeypatch, script="A SIP is patient.", model=None, **kw):
    monkeypatch.setattr(vo, "consent_problem", lambda *a, **k: None)
    d = vd.Direction(**kw)
    return vo.prepare_narration(vo.NarrationTask(task_id="n", script=script, voice_id="voice-1", direction=d), tenant_id="t",
                                brand_id="b", correlation_id="c", config=el.ElevenLabsAdapterConfig(), model_id=model, consents={})


def test_words_are_said_as_listed_and_only_whole_words():
    d = vd.Direction(say=SAY)
    assert d.spoken("A SIP is not a sip. nifty and SIPs, SIP.") == "A S I P is not a sip. Niff-tee and SIPs, S I P."
    assert d.spoken("एसआईपी और एसआईपीज") == "एस आई पी और एसआईपीज"  # a vowel sign belongs to its word
    assert [s.written for s in d.used_in("one SIP")] == ["SIP"] and vd.Direction().spoken("SIP") == "SIP"


@pytest.mark.parametrize("bad", ["12 percent", "5", "<break/>", "[laughs]", "₹", "   "])
def test_an_amount_or_a_command_cannot_be_slipped_in(bad):
    with pytest.raises(ClientError):
        vd._clean(bad, "How it is said")


def test_the_default_changes_nothing_and_a_wish_is_a_new_order(monkeypatch):
    plain = order(monkeypatch)[0].request
    assert "voice_settings" not in plain.options and plain.input_texts == ("A SIP is patient.",)
    r = order(monkeypatch, pace="slower", delivery="steady", say=SAY)[0].request
    assert r.options["voice_settings"] == {"speed": 0.9, "stability": 0.75} and r.input_texts == ("A S I P is patient.",)
    assert r.idempotency_key != plain.idempotency_key  # other audio, never the stored one
    body = el.build_tts(r, el.ElevenLabsAdapterConfig())[1]
    assert body["voice_settings"] == {"speed": 0.9, "stability": 0.75}


def test_every_model_accepts_what_is_sent_and_the_rest_is_said(monkeypatch):
    for m in sm.USABLE:
        for pace in ("slower", "normal", "faster"):
            for delivery in ("steady", "natural", "expressive"):
                got = order(monkeypatch, model=m, pace=pace, delivery=delivery)[0]
                assert got.request is not None, got.reason
                body = el.build_tts(got.request, el.ElevenLabsAdapterConfig())[1]
                sent = body.get("voice_settings") or body.get("settings") or {}
                assert ("speed" in sent) == (pace != "normal" and m not in vd.NO_PACE)
    d = vd.Direction(pace="faster", delivery="expressive")
    assert len(d.notes("eleven_v4", "elevenlabs")) == 2 and d.notes("eleven_multilingual_v2", "elevenlabs") == []
    assert "another narrator" in d.notes(None, "openai")[0] and vd.Direction().notes("eleven_v4", "openai") == []


def test_the_automatic_choice_takes_a_model_whose_pace_can_be_set():
    ask = {"language": "en", "quality": "premium", "characters": 400}
    assert sm.choose("automatic", **ask).model_id == "eleven_v4"
    c = sm.choose("automatic", paced=True, **ask)
    assert c.model_id == "eleven_multilingual_v2" and {x["reason"] for x in c.passed_over} == {"its pace cannot be set"}
    assert sm.choose("eleven_v3", paced=True, **ask).model_id == "eleven_v3"  # a named model is never replaced


def test_a_longer_reading_still_fits_into_one_request():
    d = vd.Direction(say=(vd.Say(written="ETF", spoken="exchange traded fund"),))
    text = "ETF " * 300
    n = vd.longest(d, [text], 2_000)
    assert n < 2_000 and len(d.spoken(text[:n])) <= 2_000 and vd.longest(vd.Direction(), [text], 2_000) == 2_000
    assert vd.of_record(None).plain and vd.of_record({"pace": "slower", "delivery": "natural", "say": []}).pace == "slower"
