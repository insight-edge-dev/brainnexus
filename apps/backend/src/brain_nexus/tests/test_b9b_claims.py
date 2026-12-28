"""Batch 9 lane 2: deterministic semantic claim matching, the A16 C019 source claim ledger (W11 step 3 format
``claim_ledger``) and the claims-pipeline wiring of W10 (A43 C034) and W11 (A16 C038).

DB-free and network-free; no provider (deterministic fallbacks only). Fixtures are SYNTHETIC test text, not brand
knowledge and not evidence for any gate. Invariant: the model never verifies; a mapping (lexical or semantic) is never
independent verification; semantic matching never accepts what the lexical rule refuses for a differing figure, a
negation or a direction.
"""

from __future__ import annotations

import hashlib
from types import SimpleNamespace

import pytest

from brain_nexus.agents.central_brain.claims_b8b import PipelineInput, contradicts, match, run_claims_pipeline
from brain_nexus.agents.central_brain.claims_b8b_semantic import (
    SEMANTIC_MIN,
    combine,
    quantities,
    semantic_match,
)
from brain_nexus.agents.central_brain.claims_b8b_wiring import WIRED_STEPS
from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.model_tasks import TaskBinding
from brain_nexus.agents.central_brain.planner import Planner, validate_plan
from brain_nexus.agents.central_brain.service import default_registry
from brain_nexus.memory.spaces import SYNTHETIC_SPACE, EmbeddingSpace

T, B = "t1", "b1"
REG = default_registry()
E_CPI = "Consumer price inflation rose to 5% in March 2024, subject to revision."

# (claim, evidence, semantic should map?) - SYNTHETIC paraphrase-support fixtures
PARAPHRASES = (
    ("Inflation climbed to 5 per cent in March 2024, subject to revision.", E_CPI),
    ("The Reserve Bank of India reduced the repo rate by 0.25% to 6.25%.",
     "RBI cut the repo rate by 25 basis points to 6.25 percent."),
    ("Leverage of 10 times turns a 5 percent price move into a 50 per cent gain or loss.",
     "Leverage of 10x turns a 5% price move into a 50% gain or loss on the margin."),
    ("The fund's minimum investment is Rs 1,50,000.", "Minimum investment in the fund: 1.5 lakh rupees."),
)
# (claim, evidence, why) - SYNTHETIC false-match refusal fixtures
FALSE_MATCHES = (
    ("Inflation fell to 5 per cent in March 2024.", E_CPI, "direction"),
    ("Inflation did not rise to 5% in March 2024.", E_CPI, "negation"),
    ("Inflation rose to 6% in March 2024.", E_CPI, "value"),
    ("Inflation rose to 5% in April 2024.", E_CPI, "value"),
    ("Inflation rose for 5 years until March 2024.", E_CPI, "unit"),
    ("The fund's minimum investment is Rs 1,50,000.", "Minimum investment in the fund: 1.5 crore rupees.", "value"),
)


class StepRT:
    def __init__(self, role="A16", cap="C019", tools=(), wf="W11"):
        self.step = SimpleNamespace(role_id=role, capability_id=cap, allowed_tools=tuple(tools), step_id="s3")
        self.handle, self.used = None, []
        self.binding = TaskBinding(tenant_id=T, brand_id=B, workflow_id=wf, step_id="s3", run_id="exec-b9b",
                                   correlation_id="corr-b9b", mode="deterministic")

    def use_tool(self, name):
        if name not in self.step.allowed_tools:
            raise PermissionError(name)
        self.used.append(name)


# ---- semantic matcher -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("claim,evidence", PARAPHRASES)
def test_semantic_paraphrase_support(claim, evidence):
    r = semantic_match(claim, evidence)
    assert r.matches and not r.contradicts and r.numbers_match and r.embedding == "NOT_USED", r


@pytest.mark.parametrize("claim,evidence,why", FALSE_MATCHES)
def test_semantic_false_match_refusal_never_weaker_than_lexical(claim, evidence, why):
    r = semantic_match(claim, evidence)
    assert not r.matches, (claim, r)
    lex_score, lex_nums = match(claim, evidence)
    rel, method = combine(lex_score >= 0.5 and lex_nums, contradicts(claim, evidence), r)
    assert rel != "matches", (claim, rel, method)  # whatever the lexical rule said, the pair is not mapped
    assert {"direction": r.direction_conflict, "negation": r.negation_mismatch, "value": r.value_conflict,
            "unit": r.unit_conflict}[why]


def test_semantic_never_relaxes_a_lexical_contradiction_and_tightens_a_lexical_match():
    claim, ev = "Inflation rose to 6% in March 2024.", E_CPI
    assert contradicts(claim, ev)
    assert combine(False, True, semantic_match(claim, ev))[0] == "contradicts"
    neg = "Inflation did not rise to 5% in March 2024."
    s, n = match(neg, ev)
    assert s >= 0.5 and n  # the lexical rule alone would map the negated claim
    assert combine(True, False, semantic_match(neg, ev)) == ("contradicts", "semantic")


def test_quantities_are_typed_exact_values():
    q = quantities("RBI cut by 25 bps to 6.25 per cent; Rs 1,50,000 = 1.5 lakh rupees; 10x; 2 crore; FY 2024")
    assert {(str(x.value), x.unit) for x in q} >= {("0.25", "%"), ("6.25", "%"), ("1.5E+5", "INR"), ("1E+1", "x")}
    assert ("6.5", "%") not in {(str(x.value), x.unit) for x in quantities("6.5 years")}


class _Embed:
    def __init__(self, space, sim):
        self.space, self.sim, self.calls = space, sim, 0

    def similarity(self, a, b):
        self.calls += 1
        return self.sim


def test_embedding_space_only_when_verified_real_and_only_confirms():
    claim, ev = PARAPHRASES[0]
    synthetic = _Embed(SYNTHETIC_SPACE, 0.0)
    assert semantic_match(claim, ev, synthetic).matches and synthetic.calls == 0  # synthetic space never consulted
    proposed = _Embed(EmbeddingSpace("openai:m:1536", "openai", "m", 1536, "l2", "PROPOSED", False), 0.0)
    assert semantic_match(claim, ev, proposed).matches and proposed.calls == 0  # unverified space never consulted
    verified = EmbeddingSpace("openai:m:1536", "openai", "m", 1536, "l2", "VERIFIED", False)
    low = semantic_match(claim, ev, _Embed(verified, 0.1))
    assert not low.matches and low.embedding == "REFUSED"
    assert semantic_match(claim, ev, _Embed(verified, 0.95)).embedding == "CONFIRMED"
    unrelated = _Embed(verified, 0.99)  # a high similarity never creates a match the deterministic rule refused
    assert not semantic_match(*FALSE_MATCHES[0][:2], unrelated).matches


# ---- pipeline integration -------------------------------------------------------------------------------------
def _ev(item_id, text, origin="human", approval="APPROVED"):
    return {"item_id": item_id, "text": text, "source_ref": f"synthetic:{item_id}", "origin": origin,
            "approval": approval, "store": "memory_items"}


def _pipe(text, evidence, semantic=True):
    return run_claims_pipeline(StepRT(), PipelineInput(text=text, evidence=evidence, financial=True,
                                                       semantic=semantic), role_id="A16", capability_id="C019")


def test_pipeline_maps_paraphrase_semantically_and_refuses_negation():
    text = "Inflation climbed to 5 per cent in March 2024."
    on, off = _pipe(text, [_ev("k-cpi", E_CPI)]), _pipe(text, [_ev("k-cpi", E_CPI)], semantic=False)
    assert on.claims[0].verdict == "SUPPORTED" and on.claims[0].sources[0].method == "semantic"
    assert on.claims[0].independently_verified is False and on.requires_human_approval is True
    assert off.claims[0].verdict != "SUPPORTED"  # the B8-B lexical rule alone falls to UNSUPPORTED (safe)
    neg = _pipe("Inflation did not rise to 5% in March 2024.", [_ev("k-cpi", E_CPI)])
    assert neg.claims[0].verdict == "CONTRADICTED"
    ctx_only = _pipe(text, [_ev("m-1", E_CPI, origin="model", approval="PENDING")])
    assert ctx_only.claims[0].verdict == "UNVERIFIED"  # semantic mapping to unapproved memory is never support


# ---- C019 source claim ledger ---------------------------------------------------------------------------------
def _c019(text, sentences, knowledge, **over):
    impl = REG.implementation("A16", "C019", "W11")
    d = dict(payload=text, payload_sha256=hashlib.sha256(text.encode()).hexdigest(),
             sentences=[{"text": s, "support": list(sp)} for s, sp in sentences],
             knowledge=[{"item_id": k, "text": v} for k, v in knowledge], author_role="A15", workflow_id="W11",
             financial=True)
    d.update(over)
    rt = StepRT(tools=impl.tools)
    hr = impl.handler(rt, impl.input_model.model_validate(d))
    return hr, {r["statement"][:30]: r for r in hr.output.claim_ledger}


def test_c019_ledger_maps_references_dates_caveats_and_wording():
    s = "Inflation climbed to 5 per cent in March 2024, subject to revision."
    hr, rows = _c019(s, [(s, ["k-cpi"])], [("k-cpi", E_CPI)])
    r = rows[s[:30]]
    assert r["verdict"] == "SUPPORTED" and r["decision"] == "MAPPED" and r["hold_reasons"] == []
    assert r["references"][0]["evidence_id"] == "k-cpi" and r["references"][0]["method"] in ("semantic", "lexical+semantic")
    assert r["approved_wording"] == E_CPI and "march 2024" in r["dates"]["source"]
    assert r["caveats"]["source"] == ["subject to"] == r["caveats"]["claim"]
    assert r["independently_verified"] is False and r["verified_at"] is None
    out = hr.output
    assert out.ledger_summary["mapped_coverage"] == 1.0 and out.ledger_summary["verified"] == 0
    assert out.ledger_summary["corrections"].startswith("UNAVAILABLE") and len(out.ledger_sha256) == 64
    assert out.claims_pipeline is not None and out.claims_pipeline.model_can_verify is False


def test_c019_holds_unsupported_conflicting_and_dropped_caveats():
    sents = ["Inflation fell to 5 per cent in March 2024.",  # conflicting direction
             "Inflation rose to 5% in March 2024.",  # drops the source caveat
             "Gold outperformed equities by 12% over 10 years."]  # unsupported
    text = " ".join(sents)
    hr, rows = _c019(text, [(x, ["k-cpi"]) for x in sents[:2]] + [(sents[2], [])], [("k-cpi", E_CPI)])
    assert rows[sents[0][:30]]["verdict"] == "CONTRADICTED" and rows[sents[0][:30]]["decision"] == "HOLD"
    assert any("caveat" in h for h in rows[sents[1][:30]]["hold_reasons"])
    assert rows[sents[2][:30]]["verdict"] == "UNSUPPORTED" and rows[sents[2][:30]]["decision"] == "HOLD"
    assert hr.status is ResultStatus.HELD and hr.output.decision in ("RETURN_TO_DRAFT_OWNER", "BLOCKED")
    blocked, _ = _c019("Earn assured returns with zero risk.", [("Earn assured returns with zero risk.", [])], [])
    assert blocked.output.decision == "BLOCKED"
    with pytest.raises(PermissionError):  # same self-check refusal as C038
        _c019(text, [], [], author_role="A16")


@pytest.mark.parametrize("said,verdict", [("Inflation in India rose to 5% in March 2024.", "UNVERIFIED"), ("Inflation in Japan rose to 5% in March 2024.", "SUPPORTED")])
def test_a_figure_of_another_place_is_held(said, verdict):
    """Every number and almost every word is in the source, but it speaks about another country (QA501-Q06-04)."""
    source = "Inflation in Japan rose to 5% in March 2024."
    lexical, same_numbers = match(said, source)
    assert lexical >= 0.5 and same_numbers  # the words alone would let it pass
    hr, rows = _c019(said, [(said, ["k-jp"])], [("k-jp", source)])
    r = rows[said[:30]]
    assert (r["verdict"], r["decision"]) == (verdict, "MAPPED" if verdict == "SUPPORTED" else "HOLD")
    assert (hr.status is ResultStatus.HELD) == (verdict != "SUPPORTED")


def test_c019_routes_only_for_claim_ledger_format():
    from brain_nexus.tests import test_cb_article_skills as at

    p = Planner(REG)
    assert p.route("W11", 3, "A16", "article", "claim_ledger").capability_id == "C019"
    for fmt in (None, "text", "glossary"):
        d = p.route("W11", 3, "A16", "article", fmt)
        assert d.capability_id == "C038"
        assert {r.capability_id: r.reason for r in d.rejected}["C019"] == "step 3 output is produced by C038 (step pin)"
    req = at._req().model_copy(update={"format": "claim_ledger"})
    plan = p.plan(normalize(req), at._ctx(req))
    assert [s.capability_id for s in plan.steps] == ["C014", "C065", "C019", "C066", "C067", "C036", "O41"]
    assert validate_plan(plan, REG).valid
    assert REG.declared_workflows("A16", "C019") == ("W11",)
    assert p.route("W06", 4, "A16", "whatsapp", "claim_ledger").capability_id == "C038"  # W06 keeps C038


def test_c019_w11_chain_through_input_builders():
    from brain_nexus.agents.central_brain.service import CentralBrain
    from brain_nexus.tests import test_cb_article_skills as at

    from brain_nexus.agents.central_brain.contracts import ContextItem, ContextStatus, Trust

    req = at._req().model_copy(update={"format": "claim_ledger"})
    base_ctx, obj = at._ctx(req), normalize(req)
    limits = ContextItem(key="execution_constraints", status=ContextStatus.AVAILABLE,
                         value={"format_limit_chars": 1000}, source="config", trust=Trust.SYSTEM)
    ctx = base_ctx.model_copy(update={"items": (*base_ctx.items, limits)})
    plan = Planner(REG).plan(obj, ctx)
    brain = object.__new__(CentralBrain)
    brain.registry = REG
    prior: dict = {}
    for s in plan.steps[:3]:
        impl = REG.implementation(s.role_id, s.capability_id, "W11")
        inputs = brain._build_inputs(plan, s.step_id, ctx, obj, prior)  # C019 gets C038's inputs
        res = impl.handler(at.FakeRT(impl.tools) if hasattr(at, "FakeRT") else StepRT(tools=impl.tools),
                           impl.input_model.model_validate(inputs))
        prior[s.step_id] = res.output.model_dump(mode="json")
    out = prior[plan.steps[2].step_id]
    assert out["claim_ledger"] is not None and out["ledger_summary"]["verified"] == 0
    assert out["asset_sha256"] == prior[plan.steps[1].step_id]["payload_sha256"]


# ---- W10 / W11 wiring -----------------------------------------------------------------------------------------
def test_w11_factcheck_wired_blocks_and_records_report():
    impl = REG.implementation("A16", "C038", "W11")
    assert impl.handler.__name__ == "content_factual_qa_with_claims_pipeline" and impl.version.endswith("+b8b")
    text = "Earn assured returns with zero risk using our secret strategy.\nLeverage increases both gains and losses."
    inp = impl.input_model.model_validate(dict(
        payload=text, payload_sha256=hashlib.sha256(text.encode()).hexdigest(),
        sentences=[{"text": "Leverage increases both gains and losses.", "support": ["k-lev"]}],
        knowledge=[{"item_id": "k-lev", "text": "Leverage increases both gains and losses."}], author_role="A15",
        financial=True, workflow_id="W11"))
    hr = impl.handler(StepRT("A16", "C038", impl.tools, wf="W11"), inp)
    assert hr.output.decision == "BLOCKED" and hr.status is ResultStatus.HELD
    assert hr.output.claims_pipeline is not None and hr.output.claims_pipeline.decision_effect == "BLOCK"


def test_w10_review_wired_blocks_misleading_promotion():
    from brain_nexus.tests import test_cb_creative_skills as cs

    impl = REG.implementation("A43", "C034", "W10")
    assert impl.handler.__name__ == "creative_rights_review_with_claims_pipeline" and impl.uses_provider is False
    assert "claims_pipeline" in impl.output_model.model_fields
    concept, deck, design, qa, pkg = cs._chain()
    good = cs._review_input(deck, design, pkg).model_dump(mode="python")
    ok = impl.handler(StepRT("A43", "C034", impl.tools, wf="W10"), impl.input_model.model_validate(good))
    assert ok.output.decision == "HOLD_FOR_HUMAN_APPROVAL"  # the wiring never relaxes or upgrades
    assert ok.output.claims_pipeline is not None and ok.output.claims_pipeline.requires_human_approval is True
    base = cs.c.creative_rights_review(cs._rt("C034"), cs._review_input(deck, design, pkg))
    bad_slide = deck.slides[1].model_copy(update={"body": "Earn assured returns with zero risk using our strategy."})
    bad = cs._review_input(deck, design, pkg, slides=(deck.slides[0], bad_slide) + deck.slides[2:])
    assert cs.c.creative_rights_review(cs._rt("C034"), bad).output.decision == "HOLD_FOR_HUMAN_APPROVAL"  # base misses it
    hr = impl.handler(StepRT("A43", "C034", impl.tools, wf="W10"),
                      impl.input_model.model_validate(bad.model_dump(mode="python")))
    assert hr.output.decision == "BLOCKED" and hr.status is ResultStatus.HELD
    assert base.output.decision == "HOLD_FOR_HUMAN_APPROVAL"


def test_wired_steps_registered_and_mapped():
    assert {("W10", "A43", "C034"), ("W11", "A16", "C038"), ("W11", "A16", "C019")} <= WIRED_STEPS
    for wf, role, cap in WIRED_STEPS:
        impl = REG.implementation(role, cap, wf)
        assert impl is not None and REG.is_mapped(role, cap, wf) and impl.uses_provider is False
        assert "claims_pipeline" in impl.output_model.model_fields
    assert SEMANTIC_MIN > 0.5  # stricter than the lexical MATCH_MIN


# ---- home integration (2026-12-21): a bare heading is not contradicted by an unrelated "not" ---------------------
E_SIZING = ("Position size should follow from the distance to your stop-loss and the amount you are prepared to risk, "
            "not from how confident you feel.")


def test_unrelated_negated_clause_does_not_contradict_a_heading():
    r = semantic_match("Placing a stop-loss.", E_SIZING)
    assert not r.negation_mismatch and not r.contradicts, r  # the "not" belongs to another clause
    assert not contradicts("Placing a stop-loss.", E_SIZING)


def test_overlapping_negated_clause_still_counts():
    r = semantic_match("Returns on this fund are guaranteed every year.", "Returns on this fund, however, are not guaranteed every year.")
    assert r.negation_mismatch and r.contradicts and not r.matches, r
    r2 = semantic_match("Inflation did not rise to 5% in March 2024.", E_CPI)
    assert r2.negation_mismatch and r2.contradicts and not r2.matches, r2


def test_a_claims_own_unrelated_denial_is_no_contradiction_and_no_support():
    """Mission 43: two approved sentences about position size must not contradict each other."""
    other = ("Position sizing links the distance to your stop-loss with the amount you are willing to risk, so every "
             "trade risks a similar, planned share of the account balance.")
    r = semantic_match(E_SIZING, other)
    assert not r.contradicts and not r.matches and r.negation_mismatch, r  # it needs its own approved source
    assert semantic_match(E_SIZING, E_SIZING).matches
    # a denial that shares the subject is a contradiction, wherever the clause stands
    r2 = semantic_match("For a beginner, returns on this fund are not guaranteed.", "Returns on this fund are guaranteed.")
    assert r2.contradicts and not r2.matches, r2
    # and an added denial of its own is never supported by a source that does not state it
    r3 = semantic_match("A stop-loss order limits a loss, so an account never disappears.",
                        "A stop-loss order limits a loss.")
    assert not r3.matches, r3


def test_direction_and_value_conflicts_unchanged():
    assert semantic_match("Inflation fell to 5 per cent in March 2024.", E_CPI).direction_conflict
    assert semantic_match("Inflation rose to 6% in March 2024.", E_CPI).value_conflict
