"""Mission 41 Lane C (operator-approved beyond RC4, OP-16): the QC rubric, mandatory overrides and the verdict.

Pure unit tests: no database, no renderer, no provider. The checks over a real render are exercised in
``test_m41_lc_produce.py``.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from brain_nexus.media.creative import qc


def _c(cid: str, criterion: str, passed: bool = True, severity: str = "major", component: str = "typography",
       repairable: bool = False) -> qc.Check:
    return qc.Check(check_id=cid, criterion=criterion, passed=passed, severity=severity, component=component,
                    detail="test", repairable=repairable and not passed)


BASE = [_c(f"X-{k}", k) for k, _label, _w in qc.RUBRIC] + [
    _c("R-X", "rights", severity="blocker", component="rights"),
    _c("C-X", "compliance", severity="blocker", component="compliance"),
    _c("A-X", "authorization", severity="blocker", component="authorization")]


def test_rubric_weights_are_the_operators_and_gates_are_mandatory():
    assert {k: w for k, _label, w in qc.RUBRIC} == {
        "visual_design": 20, "financial_accuracy": 20, "professional_presentation": 15, "originality": 15,
        "brand": 10, "readability_storytelling": 10, "technical_platform": 10}
    assert sum(w for *_x, w in qc.RUBRIC) == 100
    assert set(qc.MANDATORY) == {"financial_accuracy", "rights", "compliance", "authorization"}


def test_all_checks_passing_scores_100_and_still_needs_a_human():
    crit, score = qc._criteria(BASE)
    assert score == 100.0 and all(c.score == 1.0 for c in crit) and len(crit) == len(qc.RUBRIC)
    verdict, reasons, holds, fix = qc.decide(BASE, score)
    assert verdict == "QC_PASSED_PENDING_HUMAN_REVIEW" and holds == [] and fix == []
    assert "human acceptance still required" in reasons[0]


def test_criterion_score_is_severity_weighted():
    checks = [_c("V-1", "visual_design", True, "major"), _c("V-2", "visual_design", False, "minor"),
              _c("V-3", "visual_design", True, "info"), _c("V-4", "visual_design", False, "info")]
    crit, score = qc._criteria(checks)
    v = next(c for c in crit if c.key == "visual_design")
    assert v.score == 0.75 and v.points == 15.0 and v.checks == 4 and v.failed == 2  # 3 of 4 weight; info weighs 0
    assert score == 95.0  # every other criterion has no check: full points


@pytest.mark.parametrize("criterion,category", [("financial_accuracy", "FINANCIAL_ACCURACY"), ("rights", "RIGHTS"),
                                                ("compliance", "COMPLIANCE"), ("authorization", "AUTHORIZATION")])
@pytest.mark.parametrize("severity", ["blocker", "major", "minor"])
def test_a_failing_gate_check_holds_whatever_the_aggregate(criterion, category, severity):
    checks = [*BASE, _c("GATE-1", criterion, False, severity, "compliance", repairable=True)]
    verdict, reasons, holds, fix = qc.decide(checks, 99.9)  # a near-perfect score changes nothing
    assert verdict == "HELD" and reasons[0].startswith("MANDATORY_OVERRIDE")
    assert holds == [{"category": category, "check_id": "GATE-1", "reason": "test"}]
    assert fix == []  # a mandatory hold is never "repaired"


def test_an_unrepairable_serious_failure_holds_with_its_reason():
    checks = [*BASE, _c("P-PRESENTER", "professional_presentation", False, "blocker", "presenter")]
    verdict, reasons, holds, fix = qc.decide(checks, 90.0)
    assert verdict == "HELD" and holds == [] and reasons[0].startswith("NOT_REPAIRABLE_BY_RENDER: P-PRESENTER")


def test_a_repairable_serious_failure_asks_for_a_bounded_repair():
    checks = [*BASE, _c("V-FIT:u02_1x1", "visual_design", False, "major", "typography", repairable=True),
              _c("S-SIZE:u01_1x1", "readability_storytelling", False, "minor", "typography", repairable=True)]
    _crit, score = qc._criteria(checks)
    verdict, _reasons, holds, fix = qc.decide(checks, score)
    assert verdict == "REPAIR_REQUIRED" and holds == [] and fix == ["V-FIT:u02_1x1", "S-SIZE:u01_1x1"]


def test_minor_findings_alone_pass_but_are_listed_for_improvement():
    checks = [*BASE, _c("B-KIT", "brand", False, "minor", "plan"),
              _c("S-SIZE:u01", "readability_storytelling", False, "minor", "typography", repairable=True)]
    _crit, score = qc._criteria(checks)
    assert score >= qc.PASS_SCORE
    verdict, _reasons, _holds, fix = qc.decide(checks, score)
    assert verdict == "QC_PASSED_PENDING_HUMAN_REVIEW" and fix == ["S-SIZE:u01"]


def test_low_quality_with_nothing_repairable_is_held():
    checks = [_c(f"M-{k}", k, k == "financial_accuracy", "minor") for k, _label, _w in qc.RUBRIC]
    _crit, score = qc._criteria(checks)
    assert score == 20.0  # only financial accuracy (which would otherwise hold as a mandatory gate) passes
    verdict, reasons, _holds, fix = qc.decide(checks, score)
    assert verdict == "HELD" and reasons[0].startswith("QUALITY_BELOW_THRESHOLD") and fix == []


class _AI:
    def __init__(self, boom: bool = False):
        self.boom, self.calls = boom, []

    def run(self, stage: str, inp: dict) -> tuple[dict, dict]:
        self.calls.append((stage, inp))
        if self.boom:
            raise RuntimeError("provider down")
        return ({"scores": [{"criterion": "clarity", "score": 1, "feedback": "x", "evidence_ids": []}],
                 "advisory_only": True},
                {"kind": "mock", "provider_id": "mock", "synthetic": True,
                 "reservation": {"reservation_id": "r1", "units": 5}, "fallback_reason": None})


def test_ai_evaluation_is_advisory_recorded_and_never_blocks():
    ai = _AI()
    adv = qc.advisory_evaluation(ai, "Start early. Stay consistent.")
    assert ai.calls[0][0] == "evaluation"
    assert set(ai.calls[0][1]["criteria"]) == {"clarity", "brand_voice", "platform_fit", "risk_language"}
    assert adv.kind == "mock" and adv.synthetic is True and adv.reservation == {"reservation_id": "r1", "units": 5}
    assert "ADVISORY only (weight 0)" in adv.label and adv.scores[0]["score"] == 1
    failed = qc.advisory_evaluation(_AI(boom=True), "text")
    assert failed.kind == "failed" and "RuntimeError" in failed.note
    assert qc.advisory_evaluation(None, "text").kind == "not_run"


def test_a_report_can_never_say_accepted_and_its_digest_covers_the_verdict():
    adv = qc.Advisory(kind="not_run", provider_id="none", synthetic=True)
    base = dict(report_id="qc-0123456789abcdef", tenant_id="tenant-a", brand_id="brand-a1",
                brief_id="bf-0123456789abcdef", brief_sha256="0" * 64, batch_id="bt-0123456789abcdef",
                format_key="social_static", production_manifest_sha256="1" * 64, primary_sha256="2" * 64, attempt=0,
                criteria=(), checks=tuple(BASE), score=100.0, mandatory_holds=(),
                verdict="QC_PASSED_PENDING_HUMAN_REVIEW", reasons=("ok",), repairable=(), advisory=adv)
    rep = qc.QcReport(**base)
    assert rep.human_acceptance == "NOT_ACCEPTED" and rep.output_origin == "synthetic_sandbox" and rep.synthetic
    assert "NOT DECIDED BY CODE" in rep.commercial_acceptance
    with pytest.raises(ValidationError):
        qc.QcReport(**base, human_acceptance="ACCEPTED")
    with pytest.raises(ValidationError):
        qc.QcReport(**{**base, "verdict": "ACCEPTED"})
    held = rep.model_copy(update={"verdict": "HELD"})
    assert qc.report_digest(rep) != qc.report_digest(held)
    assert qc.CreativeQcReport is qc.QcReport and qc.CreativeQcCheck is qc.Check  # unique contract names
