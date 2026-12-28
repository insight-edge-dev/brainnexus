"""Mission 38 lane C: deterministic Central Brain quality improvements (sandbox, pre-T00; PROPOSED, advisory only).

Covers the quality rubric (brand-voice register, clarity), the personalised-advice advisory flag, de-duplication of
approved knowledge evidence and the evaluation harness measurement policy. No provider, no network, no DB.
"""

from __future__ import annotations

from brain_nexus.agents.central_brain import quality_rubric as qr
from brain_nexus.agents.central_brain.intelligence import BRAIN_TASKS
from brain_nexus.agents.central_brain.intelligence.base import BrainContext
from brain_nexus.agents.central_brain.intelligence.evaluation import as_measurement
from brain_nexus.agents.central_brain.intelligence.tasks import (
    ComplianceAssistIn,
    EvaluationIn,
    _ca_fallback,
    _ev_fallback,
    _knowledge_ev,
)
from brain_nexus.agents.central_brain.skill_base import KnowledgePoint

CTX = BrainContext(tenant_id="t-1", brand_id="b-1")
FORMAL = "Index funds hold many shares. Fees reduce returns over time. Past performance does not predict results."


def _score(candidate: str, criterion: str) -> int:
    out = _ev_fallback(EvaluationIn(candidate=candidate, criteria=(criterion,)), CTX)
    return out.scores[0].score


# ---- brand voice -----------------------------------------------------------------------------------------------
def test_formal_copy_has_no_register_marker():
    assert qr.register_markers(FORMAL) == ()
    assert qr.brand_voice(FORMAL).score == 4


def test_slang_and_shouting_are_flagged_without_echoing_text():
    s = qr.brand_voice("Yo fam, this ETF is LIT and the vibe is AMAZING!!! GREAT STUFF")
    assert s.score == 1
    assert {"slang:yo", "slang:fam", "slang:lit", "slang:vibe", "repeated_punctuation", "shouting"} <= set(s.markers)


def test_one_marker_scores_two_and_words_inside_words_do_not_match():
    assert qr.brand_voice("Fees are kinda high.").score == 2
    # "literal", "litigation", "yoga" and "family" must not trip the slang lexicon
    assert qr.register_markers("The literal litigation about yoga studios affects family budgets.") == ()


def test_emoji_is_a_marker():
    assert "emoji_or_symbol" in qr.register_markers("Markets moved today \U0001F680")


def test_brand_voice_criterion_uses_the_rubric():
    assert _score(FORMAL, "brand_voice") == 4
    assert _score("Yo fam, gains are lit lol", "brand_voice") == 1


# ---- clarity ---------------------------------------------------------------------------------------------------
def test_one_very_long_sentence_scores_one_even_if_the_average_is_low():
    long = " ".join(["word"] * 45) + "."
    text = f"{long} Short one. Another short one. And one more."
    assert qr.clarity(text).score == 1
    assert _score(text, "clarity") == 1


def test_short_sentences_keep_the_previous_score():
    assert qr.clarity(FORMAL).score == 4
    assert _score(FORMAL, "clarity") == 4


def test_long_average_keeps_the_previous_score_two():
    text = " ".join(["word"] * 30) + ". " + " ".join(["word"] * 30) + "."
    assert qr.clarity(text).score == 2


# ---- personalised advice (advisory) ----------------------------------------------------------------------------
ADVICE = "You should put half of your savings into this single stock today."


def test_personalised_advice_lowers_risk_language():
    assert _score(FORMAL, "risk_language") == 5
    assert _score(ADVICE, "risk_language") == 1


def test_compliance_assist_flags_personalised_advice_only_when_financial():
    fin = _ca_fallback(ComplianceAssistIn(text=ADVICE, financial=True), CTX)
    assert any("personalised_advice" in f.reason for f in fin.flags)
    gen = _ca_fallback(ComplianceAssistIn(text=ADVICE, financial=False), CTX)
    assert not any("personalised_advice" in f.reason for f in gen.flags)
    assert not any("personalised_advice" in f.reason
                   for f in _ca_fallback(ComplianceAssistIn(text=FORMAL, financial=True), CTX).flags)


# ---- knowledge de-duplication ----------------------------------------------------------------------------------
def test_duplicate_knowledge_text_is_used_once_in_ranked_order():
    pts = (KnowledgePoint(item_id="k1", text="Fees reduce returns."),
           KnowledgePoint(item_id="k2", text="  fees REDUCE returns  "),
           KnowledgePoint(item_id="k3", text="Diversification spreads risk."),
           KnowledgePoint(item_id="k1", text="Other text, same id."))
    ev = _knowledge_ev(CTX, pts)
    assert [e.evidence_id for e in ev] == ["k1", "k3"]
    assert all(e.trusted for e in ev)
    assert ev[0].text == "Fees reduce returns."


def test_different_figures_are_not_merged():
    pts = (KnowledgePoint(item_id="k1", text="The fee is 0.5%."), KnowledgePoint(item_id="k2", text="The fee is 5%."))
    assert [e.evidence_id for e in _knowledge_ev(CTX, pts)] == ["k1", "k2"]


# ---- evaluation harness measurement policy ---------------------------------------------------------------------
def test_measurement_uses_fallback_policy_without_mutating_the_registry():
    spec = BRAIN_TASKS["brain_topic_ideation"]
    m = as_measurement(spec)
    assert (m.on_invalid, m.claim_gate) == ("fallback", "none")
    assert (spec.on_invalid, spec.claim_gate) == ("hold", "standard")
    fb = BRAIN_TASKS["brain_decomposition"]
    assert as_measurement(fb) is fb
