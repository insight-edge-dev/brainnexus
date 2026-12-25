"""ElevenLabs speech models and credits without a database: the documented table, the choice, the request of each model, what
is billed, the account reading, and a cached avatar list that a broken reading cannot replace."""

from __future__ import annotations

import pytest

from brain_nexus.connectors import speech_models as sm
from brain_nexus.connectors.adapters import elevenlabs_adapter as el
from brain_nexus.connectors.provider_types import Operation, ProviderError, ProviderRequest
from brain_nexus.media import presenter_catalog as pc
from brain_nexus.media import provider_pipeline as pp
from brain_nexus.media import voice_tasks as vo
from brain_nexus.workflows.automation import definition as D


def request(model, text="Risk first.", **options):
    return ProviderRequest(idempotency_key="speech-model-1", correlation_id="c", tenant_id="t", brand_id="b",
                           provider_id="elevenlabs", operation=Operation.SPEECH, model_id=model, input_texts=(text,),
                           max_output_units=1, options={"voice_id": "voice-1", "language": "hi", **options})


def test_every_option_exists_everywhere_and_live_models_are_never_ordered():
    assert set(pp.OPTIONS["speech_model"]) == {"automatic", *sm.USABLE} and set(sm.USABLE) <= set(el.MODEL_CHAR_LIMITS)
    field = D.SelectVoiceCfg.model_fields["speech_model"].annotation.__args__
    assert set(field) == {"inherit", *pp.OPTIONS["speech_model"]}
    for k, m in sm.DOCUMENTED.items():
        if m.route == "live":
            assert m.usable and k not in pp.OPTIONS["speech_model"]
            with pytest.raises(ProviderError):
                el.build_tts(request(k), el.ElevenLabsAdapterConfig())


def test_each_model_gets_its_documented_request():
    cfg = el.ElevenLabsAdapterConfig()
    path, body, _ = el.build_tts(request("eleven_v4", voice_settings={"stability": 0.4, "similarity_boost": 0.8}, seed=7), cfg)
    assert path == "/v1/text-to-dialogue?output_format=mp3_44100_128"
    assert body == {"model_id": "eleven_v4", "language_code": "hi", "seed": 7, "inputs": [{"text": "Risk first.", "voice_id":
                    "voice-1"}], "settings": {"stability": 0.4, "similarity": 0.8}}
    with pytest.raises(ProviderError, match="only stability"):
        el.build_tts(request("eleven_v4", voice_settings={"speed": 1.1}), cfg)
    with pytest.raises(ProviderError, match="2000-character"):
        el.build_tts(request("eleven_v4", "x" * 2001), cfg)
    path, body, _ = el.build_tts(request("eleven_v3"), cfg)
    assert path.startswith("/v1/text-to-speech/voice-1?") and body["language_code"] == "hi"
    assert "language_code" not in el.build_tts(request("eleven_multilingual_v2"), cfg)[1]
    with pytest.raises(ProviderError, match="language"):
        el.build_tts(request("eleven_flash_v2"), cfg)  # English only


def test_dollars_are_billed_per_character_and_credits_by_the_models_factor():
    assert el.characters_billed("eleven_multilingual_v2", 1000) == 1000
    assert el.characters_billed("eleven_flash_v2_5", 500) == 1000   # half a credit a character is not half the price
    assert el.characters_billed("eleven_v4_turbo", 500) is None and el.characters_billed("eleven_v3", None) is None
    assert sm.credits(sm.DOCUMENTED["eleven_flash_v2_5"], 1001) == 501
    assert sm.credits(sm.DOCUMENTED["eleven_v4_turbo"], 1000) == 1000  # not known: at least one each, never nothing
    assert sm.credits(None, 10, voice_rate=2.5) == 25 and sm.credits(None, 10, voice_rate=0.0) == 10


def test_the_choice_follows_language_length_quality_price_and_credits():
    auto = lambda **kw: sm.choose("automatic", **{"language": "en", **kw})  # noqa: E731
    assert auto(quality="premium", characters=500).model_id == "eleven_v4"
    assert auto(quality="premium", characters=9000).model_id == "eleven_multilingual_v2"
    assert auto(quality="economy", characters=9000).model_id == "eleven_flash_v2_5"
    c = auto(quality="premium", characters=500, simulated=False)  # nobody read the account's list: nothing on a guess
    assert c.model_id == "eleven_multilingual_v2" and "not read yet" in c.passed_over[0]["reason"]
    c = auto(quality="standard", characters=1000, left_credits=600)
    assert c.model_id == "eleven_flash_v2_5" and "1000 credits, 600" in c.passed_over[0]["reason"]
    assert auto(characters=1000, left_microcredits=10_000).model_id is None
    assert sm.choose(None, language="en").model_id == "eleven_multilingual_v2" and not sm.choose(None, language="en").automatic
    named = sm.choose("eleven_flash_v2", language="hi")
    assert named.model_id == "eleven_flash_v2" and "'hi'" in named.passed_over[0]["reason"]  # held, never replaced


def test_an_order_without_a_stored_choice_never_guesses_a_model():
    assert vo.settled_model("automatic", language="en", characters=300) == "eleven_multilingual_v2"
    assert vo.settled_model("eleven_v3", language="en", characters=300) == "eleven_v3" and vo.settled_model(
        None, language="en", characters=300) is None


def test_the_plan_answer_keeps_plan_and_credits_only():
    p = el.plan_of({"tier": "creator", "status": "active", "character_count": 12, "character_limit": 131_000,
                    "next_character_count_reset_unix": 5, "currency": "usd", "first_name": "X"})
    assert p == ("creator", "active", 12, 131_000, 5)
    assert el.plan_of({"tier": "x y", "character_limit": True}) == (None, None, None, None, None)


def test_a_cut_or_empty_avatar_reading_never_replaces_the_stored_list(tmp_path):
    f = tmp_path / "c.json"
    rows = [{"avatar_id": f"a{i}", "name": f"N{i}"} for i in range(10)]
    pc.write_cache("avatars", rows, scope="public", path=f, complete=True)
    first = pc.load_cache(f)["avatars"]
    out = pc.write_cache("avatars", [{"avatar_id": "a1", "name": "New"}, {"avatar_id": "b", "name": "B"}], scope="public",
                         path=f, complete=False)
    now = pc.load_cache(f)["avatars"]
    assert out["kept_from_earlier"] == 9 and len(now["items"]) == 11 and now["complete"] is True
    assert now["fetched_at"] == first["fetched_at"] and {r["avatar_id"]: r["name"] for r in now["items"]}["a1"] == "New"
    pc.write_cache("avatars", [], scope="public", path=f, complete=True)
    assert len(pc.load_cache(f)["avatars"]["items"]) == 11
    pc.write_cache("avatars", rows[:8], scope="public", path=f, complete=True)  # a whole, plausible list does replace it
    assert len(pc.load_cache(f)["avatars"]["items"]) == 8
