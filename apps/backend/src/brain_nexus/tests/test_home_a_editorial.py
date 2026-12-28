"""Home lane A: deterministic editorial planning + brand consistency rules (agents/central_brain/editorial_rules)."""

from __future__ import annotations

import pytest

from brain_nexus.agents.central_brain import editorial_rules as er
from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER
from brain_nexus.agents.central_brain.seed_knowledge import ITEMS

SEED_TONE = next(t for k, _title, t, _ in ITEMS if k == "tone")
GUIDE = [SEED_TONE, 'Prefer "systematic investment plan" over "SIP scheme". Use "risk", not "danger".',
         'Avoid: "get rich quick", "no-brainer"; never say "jackpot".', 'Always include "Mutual fund".',
         "No emojis. No exclamation marks."]
GOOD_BRIEF = {"topic": "SIP basics", "platform": "whatsapp", "format": "whatsapp_educational",
              "objective": "explain SIPs", "audience": "beginners", "tone_source": "brand_guidelines",
              "key_points": [{"item_id": "k1", "text": "A SIP invests a fixed amount regularly."}],
              "financial": True, "disclaimer_required": True, "cta": None}


# ---- brief completeness -------------------------------------------------------------------------------------------
def test_complete_brief_has_no_findings():
    assert er.brief_completeness(GOOD_BRIEF) == []


@pytest.mark.parametrize("change,rule,sev", [
    ({"topic": ""}, "brief.topic_missing", "HOLD"), ({"audience": None}, "brief.audience_missing", "HOLD"),
    ({"format": "tiktok"}, "brief.format_unknown", "HOLD"), ({"key_points": []}, "brief.no_knowledge", "HOLD"),
    ({"key_points": [{"item_id": "", "text": "x"}]}, "brief.point_without_evidence", "HOLD"),
    ({"tone_source": None}, "brief.tone_source_missing", "HOLD"),
    ({"disclaimer_required": False}, "brief.disclaimer_not_required", "BLOCK"),
    ({"cta": "Join now"}, "brief.cta_in_financial", "BLOCK"),
])
def test_incomplete_brief_is_flagged(change, rule, sev):
    f = er.brief_completeness(GOOD_BRIEF | change)
    assert any(x.rule == rule and x.severity == sev for x in f)


# ---- voice parsing ---------------------------------------------------------------------------------------------
def test_voice_rules_from_seed_tone_and_directives():
    v = er.brand_voice_from_guidelines(GUIDE)
    assert v.max_sentence_words == (20, "guideline[0]") and v.no_hype == "guideline[0]"
    assert v.no_promises == "guideline[0]"
    assert ("systematic investment plan", "SIP scheme", "guideline[1]") in v.prefer
    assert ("risk", "danger", "guideline[1]") in v.prefer
    assert {b for b, _ in v.banned} == {"get rich quick", "no-brainer", "jackpot"}
    assert v.required == (("Mutual fund", "guideline[3]"),)
    assert v.no_emoji and v.no_exclamation
    assert "Plain, calm, beginner-friendly English." in v.unparsed  # prose without a directive is not a rule


@pytest.mark.parametrize("said", ["Say 'loaf' instead of 'product'.", "Say \u2018loaf\u2019 instead of \u2018product\u2019.", 'Write "loaf" rather than "product".'])
def test_say_one_word_instead_of_another_is_a_rule(said):  # the example the settings page gives
    v = er.brand_voice_from_guidelines([said])
    assert v.prefer == (("loaf", "product", "guideline[0]"),) and v.banned == () and v.unparsed == ()


def test_avoid_hype_is_not_a_banned_phrase_list():
    v = er.brand_voice_from_guidelines(["Avoid hype."])
    assert v.no_hype and v.banned == ()


def test_empty_guidelines_produce_no_rules():
    v = er.brand_voice_from_guidelines([])
    assert v == er.BrandVoice()


# ---- copy checks -------------------------------------------------------------------------------------------------
VOICE = er.brand_voice_from_guidelines(GUIDE)
CLEAN = (f"*SIP basics*\n\nMutual fund SIPs invest a fixed amount at regular intervals.\n"
         f"• A systematic investment plan spreads purchases over time.\n\n{FINANCE_DISCLAIMER}")


def test_clean_copy_passes():
    f = er.check_copy(CLEAN, VOICE, "whatsapp_educational", title="SIP basics", financial=True)
    assert f == [] and er.verdict(f) == "PASS"


@pytest.mark.parametrize("text,rule,sev", [
    (CLEAN + "\nThis is a no-brainer.", "voice.banned_phrase", "BLOCK"),
    (CLEAN + "\nAvoid the SIP scheme trap.", "voice.term_preference", "HOLD"),
    (CLEAN.replace("Mutual fund ", ""), "voice.required_term_missing", "HOLD"),
    (CLEAN + "\nThis plan is amazing.", "voice.hype", "HOLD"),
    (CLEAN + "\nYou will earn more.", "voice.promise", "HOLD"),
    (CLEAN + "\nStart today 🚀", "voice.emoji", "HOLD"),
    (CLEAN + "\nStart today!", "voice.exclamation", "HOLD"),
    (CLEAN + "\n" + " ".join(["word"] * 25) + ".", "voice.sentence_length", "HOLD"),
    (CLEAN.replace(FINANCE_DISCLAIMER, ""), "finance.disclaimer_missing", "BLOCK"),
    (CLEAN + "\nSubscribe for more.", "finance.cta", "BLOCK"),
    (CLEAN + "\nSee https://example.com", "format.link_not_allowed", "HOLD"),
    (CLEAN + "\n#sip", "format.hashtags", "HOLD"),
    (CLEAN + "\n" + "x" * 1000, "format.length", "BLOCK"),
    (CLEAN + "".join(f"\n• point {i}" for i in range(7)), "format.bullets", "HOLD"),
])
def test_copy_violations(text, rule, sev):
    f = er.check_copy(text, VOICE, "whatsapp_educational", title="SIP basics", financial=True)
    hit = [x for x in f if x.rule == rule]
    assert hit and hit[0].severity == sev, [x.as_dict() for x in f]
    if rule == "voice.term_preference":
        assert hit[0].suggestion == "use 'systematic investment plan'" and hit[0].source == "guideline[1]"


def test_title_rules_per_channel():
    f = er.check_copy(CLEAN, VOICE, "youtube_short", title="t" * 101, financial=True)
    assert any(x.rule == "format.title_length" for x in f)
    assert any(x.rule == "format.title_missing" for x in er.check_copy(CLEAN, VOICE, "youtube_short", financial=True))
    assert not any(x.rule == "format.title_missing" for x in er.check_copy("ok", er.BrandVoice(), "static_creative"))
    assert er.check_copy("x", er.BrandVoice(), "nope")[0].rule == "format.channel_unknown"


def test_disclaimer_exclamations_do_not_count_and_whole_words_only():
    v = er.brand_voice_from_guidelines(['Never say "win"'])
    assert not er.check_copy("Twins window.", v, "static_creative")  # 'win' only as a whole word
    assert er.check_copy("You win.", v, "static_creative")[0].rule == "voice.banned_phrase"


def test_editorial_brief_skill_reports_voice_and_findings():
    from brain_nexus.agents.central_brain.skills import BriefInput, _editorial_checks
    from brain_nexus.agents.central_brain.skill_base import KnowledgePoint

    inp = BriefInput(topic="leverage", keywords=("leverage",), financial=True, platform="whatsapp",
                     knowledge=(KnowledgePoint(item_id="k1", text="Leverage increases losses."),),
                     history_titles=(), guidelines=(SEED_TONE,))
    out = _editorial_checks(inp, "Leverage: the basics", inp.knowledge)
    assert out["brand_voice"]["no_hype"] == "guideline[0]" and out["brief_findings"] == ()
    bare = _editorial_checks(inp.model_copy(update={"guidelines": ()}), "t", ())
    assert {f["rule"] for f in bare["brief_findings"]} == {"brief.no_knowledge", "brief.tone_source_missing"}
