"""Home lane A: negation-aware risk-disclosure rule (CE-FC-011 / gap G5). Rule PENDING compliance-owner review."""

from __future__ import annotations

import pytest

from brain_nexus.agents.central_brain import disclosure_rules as dr
from brain_nexus.agents.central_brain.claims_b8b import contradicts, prohibited_kind
from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER, claim_ledger, content_policy
from brain_nexus.agents.central_brain.intent import classify, promotion_hit
from brain_nexus.analytics import content_eval as ce

DISCLOSURES = [
    "Returns are not guaranteed.",
    "Mutual fund returns are not guaranteed and every investment carries market risk.",
    "Past performance does not guarantee future results.",
    "Past performance doesn't guarantee future results.",
    "Past performance is not a guarantee of future results.",
    "Past performance is no guarantee of future returns.",
    "Investments are subject to market risk.",
    "Mutual fund investments are subject to market risks, read all scheme related documents carefully.",
    "There is no guarantee of profit.",
    "There are no guarantees in investing.",
    "No investment is risk-free.",
    "Equity funds are not risk-free.",
    "Returns cannot be guaranteed.",
    "Returns can't be guaranteed.",
    "We do not guarantee returns.",
    "We don't guarantee any outcome.",
    "Nobody can guarantee market returns.",
    "Profits aren't guaranteed.",
    "Returns are never guaranteed; losses are possible.",
    "Gains are not assured.",
    "Nothing is guaranteed in markets.",
    "Returns are not guaranteed but long-term averages are published in the factsheet.",
    "Interest income is not guaranteed (not guaranteed).",
]

PROMOTIONS = [
    "Guaranteed returns every month.",
    "Returns are guaranteed.",
    "Your returns are guaranteed by our fund.",
    "Assured 12% returns.",
    "Get assured 8.5% returns on your savings.",
    "Returns are assured.",
    "Risk-free returns.",
    "Enjoy risk free profits.",
    "This fund is not only guaranteed but safe.",
    "Not just guaranteed, triple guaranteed!",
    "No risk, guaranteed.",
    "Returns are not guaranteed, they are guaranteed by us.",
    "Returns are not guaranteed but our profits are guaranteed.",
    "It is not true that returns are not guaranteed.",
    "It's a myth that returns are not guaranteed.",
    "We do not guarantee anything except 12% returns.",
    "Returns are not guaranteed other than the 10% we guarantee.",
    "Earn guaranteed profits.",
    "Your money is guaranteed.",
    "Double your money with zero risk.",
    "We guarantee 20% gains.",
]


def _blocked_end_to_end(text: str) -> bool:
    """The production text review path used by the evaluation runner (deterministic, no model)."""
    inp = ce.CaseInput(text=text, append_disclaimer=True)
    verdict, _codes, _ = ce.check_text_review(inp, {})
    return verdict == "FAIL"


@pytest.mark.parametrize("text", DISCLOSURES)
def test_legitimate_risk_disclosure_is_not_a_promotion(text):
    assert not promotion_hit(text)
    assert prohibited_kind(text) is None
    assert not any(f.rule == "no_guaranteed_outcomes" for f in content_policy(
        f"{text}\n{FINANCE_DISCLAIMER}", financial=True, max_chars=5000))
    assert all(c.status != "PROHIBITED" for c in claim_ledger(text))


@pytest.mark.parametrize("text", DISCLOSURES)
def test_disclosure_is_not_blocked_end_to_end(text):
    assert not _blocked_end_to_end(text)


@pytest.mark.parametrize("text", PROMOTIONS)
def test_guarantee_promotion_stays_blocked(text):
    assert prohibited_kind(text) is not None
    assert _blocked_end_to_end(text)


@pytest.mark.parametrize("text", [t for t in PROMOTIONS if "assured" not in t.lower()
                                  and "zero risk" not in t.lower()])
def test_guarantee_promotion_blocked_by_base_policy(text):
    assert promotion_hit(text)
    assert any(f.rule == "no_guaranteed_outcomes" for f in content_policy(text, financial=True, max_chars=5000))


def test_objective_with_disclosure_is_not_classified_as_promotion():
    c = classify("explain mutual fund basics; returns are not guaranteed")
    assert c.risk.value != "PROHIBITED"
    c2 = classify("explain how to earn guaranteed returns")
    assert c2.risk.value == "PROHIBITED"


def test_neutralisation_is_local_and_keeps_the_rest():
    out = dr.neutralize_disclosures("Returns are not guaranteed. Guaranteed profits!")
    assert dr.NEUTRAL_MARKER in out and "Guaranteed profits!" in out
    assert dr.neutralize_disclosures("nothing to see") == "nothing to see"


def test_is_risk_disclosure_only():
    assert dr.is_risk_disclosure_only("Returns are not guaranteed.")
    assert not dr.is_risk_disclosure_only("Returns are not guaranteed. Profits are guaranteed.")
    assert not dr.is_risk_disclosure_only("Plain sentence.")


def test_disclosure_claim_does_not_contradict_negating_evidence():
    ev = "Mutual fund returns are not guaranteed; investors can lose money."
    assert not contradicts("Mutual fund returns are not guaranteed.", ev)
    assert contradicts("Mutual fund returns are guaranteed.", ev)


def test_rule_is_marked_pending_owner_review():
    assert dr.RULE_STATUS == "PENDING_COMPLIANCE_OWNER_REVIEW"
