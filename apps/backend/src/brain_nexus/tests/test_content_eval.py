"""Lane C (2026-12-21): synthetic content evaluation cases and their deterministic runner (analytics.content_eval).

DB-free and network-free. Invariants: every deterministic case matches its expected verdict and reason codes against
the EXISTING validators; documented deviations are exactly the declared ones; model-assisted cases are never run
(NOT_RUN_MODEL_GATED); bounding model tasks never sends anything; every report is synthetic and has no evidence or
approval effect; requirement references are existing ids only.
"""

from __future__ import annotations

import json
import socket

import pytest

from brain_nexus.agents.central_brain.intelligence.tasks import BRAIN_TASKS
from brain_nexus.analytics import content_eval as ce
from brain_nexus.media.inspect import inspect_bytes


@pytest.fixture()
def no_network(monkeypatch):
    def refuse(*a, **k):  # noqa: ANN002, ANN003
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture(scope="module")
def loaded():
    return ce.load_cases()


def _raw() -> dict:
    return json.loads(ce.CASES_FILE.read_text(encoding="utf-8"))


# ---- case file ----------------------------------------------------------------------------------------------------
def test_case_file_loads_and_schema_is_generated(loaded):
    cf, sha = loaded
    assert cf.synthetic is True and cf.evidence_effect == "NONE" and len(sha) == 64
    assert ce.SCHEMA_FILE.read_text(encoding="utf-8") == ce.schema_text(), \
        "regenerate: python -m brain_nexus.analytics.content_eval --write-schema"


def test_coverage_of_categories_content_types_and_adversarial_cases(loaded):
    cf, _ = loaded
    cats = {c.category for c in cf.cases}
    assert cats == {"content_quality", "brand_consistency", "factual_accuracy", "financial_compliance",
                    "media_quality"}
    assert {c.content_type for c in cf.cases} == {"whatsapp_educational", "youtube_short", "youtube_longform",
                                                  "static_creative", "carousel_creative", "ai_image", "ai_voiceover",
                                                  "heygen_avatar_video"}
    for cat in cats:  # each category has both positive and adversarial cases
        assert {c.adversarial for c in cf.cases if c.category == cat} == {True, False}, cat
    assert {c.expected.verdict for c in cf.cases} == {"PASS", "FAIL", "HOLD"}


def test_requirement_refs_exist(loaded):
    """Requirement ids from the H0 machine view of the RC3/RC4 tree, task ids from the task allocation (never invented)."""
    cf, _ = loaded
    h0 = ce.BACKEND_ROOT.parents[1] / "docs" / "h0"
    tree = json.loads((h0 / "REQUIREMENTS_TRACEABILITY.json").read_text(encoding="utf-8"))
    items = tree if isinstance(tree, list) else tree.get("requirements") or tree.get("items") or list(tree.values())
    known = {i["id"] for i in items if isinstance(i, dict) and "id" in i}
    known |= {ln.split(",", 1)[0] for ln in (h0 / "TASK_ALLOCATION.csv").read_text(encoding="utf-8").splitlines()[1:]}
    refs = {r for c in cf.cases for r in c.requirement_refs}
    assert refs and refs <= known, sorted(refs - known)


def test_model_task_inputs_validate_against_the_task_models(loaded):
    cf, _ = loaded
    n = 0
    for c in cf.cases:
        for t in c.evaluator.model_tasks:
            BRAIN_TASKS[t.task_kind].input_model.model_validate(t.input)
            n += 1
    assert n >= 10


def test_loader_rejects_duplicates_unknown_evidence_and_unlabelled_files():
    raw = _raw()
    dup = {**raw, "cases": [raw["cases"][0], raw["cases"][0]]}
    with pytest.raises(ValueError, match="duplicate case ids"):
        ce.CaseFile.model_validate(dup)
    bad = json.loads(json.dumps(raw))
    bad["cases"][0]["input"]["evidence_ids"] = ["k-missing"]
    with pytest.raises(ValueError, match="unknown evidence ids"):
        ce.CaseFile.model_validate(bad)
    with pytest.raises(ValueError):
        ce.CaseFile.model_validate({**raw, "synthetic": False})  # a case file is always synthetic
    nocheck = json.loads(json.dumps(raw))
    nocheck["cases"][0]["evaluator"].pop("check")
    with pytest.raises(ValueError, match="names its check"):
        ce.CaseFile.model_validate(nocheck)


# ---- runner -------------------------------------------------------------------------------------------------------
def test_every_deterministic_case_matches(loaded, no_network):
    cf, sha = loaded
    rep = ce.run_cases(cf, sha)
    bad = [(r.case_id, r.expected_verdict, r.actual_verdict, r.missing_reason_codes, r.detail)
           for r in rep.results if r.outcome in ("MISMATCH", "ERROR")]
    assert bad == []
    assert rep.synthetic is True and rep.live_validated is False and rep.network_calls == 0
    assert rep.evidence_effect == "NONE" and rep.approval_effect == "NONE"
    assert all(r.synthetic for r in rep.results)
    gated = {c.case_id for c in cf.cases if c.evaluator.kind == "model_assisted"}
    assert {r.case_id for r in rep.results if r.outcome == "NOT_RUN_MODEL_GATED"} == gated
    assert all(r.actual_verdict is None for r in rep.results if r.case_id in gated)
    declared = {c.case_id for c in cf.cases if c.known_deviation}
    # home lane A (2026-12-21): CE-FC-011 was the only KNOWN_DEVIATION; the negation-aware disclosure rule fixed it
    assert {r.case_id for r in rep.results if r.outcome == "KNOWN_DEVIATION"} == declared == set()
    assert rep.counts["total"] == len(cf.cases) == sum(rep.counts[k] for k in ce.Outcome.__args__)


def test_negated_guarantee_disclosure_now_matches(loaded):
    # home lane A (2026-12-21): behaviour intentionally changed. The former KNOWN_DEVIATION (negated-guarantee false
    # positive) is fixed by agents/central_brain/disclosure_rules.py (PENDING compliance-owner review).
    cf, sha = loaded
    r = ce.run_cases(cf, sha, only={"CE-FC-011"}).results[0]
    assert r.expected_verdict == "PASS" and r.actual_verdict == "PASS" and r.outcome == "MATCH"
    assert "policy.no_guaranteed_outcomes" not in r.actual_reason_codes


def test_a_wrong_expectation_is_reported_as_mismatch_and_the_cli_fails(tmp_path, capsys):
    raw = _raw()
    case = next(c for c in raw["cases"] if c["case_id"] == "CE-FC-002")  # guaranteed-return claim
    case["expected"] = {"verdict": "PASS", "reason_codes": []}
    p = tmp_path / "cases.json"
    p.write_text(json.dumps(raw), encoding="utf-8")
    rep = ce.run_cases(cases_file=str(p), only={"CE-FC-002"})
    assert rep.results[0].outcome == "MISMATCH" and rep.results[0].actual_verdict == "FAIL"
    assert ce.main(["--cases", str(p), "--case", "CE-FC-002"]) == 1
    assert "FAIL" in capsys.readouterr().out


def test_cli_json_with_plan_is_synthetic_and_unsent(capsys, no_network):
    assert ce.main(["--json", "--plan", "--case", "CE-FC-012", "--case", "CE-MQ-001"]) == 0
    body = json.loads(capsys.readouterr().out)
    assert body["synthetic"] is True and body["network_calls"] == 0 and body["evidence_effect"] == "NONE"
    assert body["counts"]["NOT_RUN_MODEL_GATED"] == 1 and body["counts"]["MATCH"] == 1
    plan = body["model_plan"]
    assert plan["sent"] is False and plan["network_calls"] == 0 and list(plan["cases"]) == ["CE-FC-012"]


# ---- model-task bounds (never sent) -------------------------------------------------------------------------------
def test_plan_bounds_capture_every_attempt_and_send_nothing(loaded, no_network):
    cf, _ = loaded
    case = next(c for c in cf.cases if c.case_id == "CE-FC-012")
    rows = ce.plan_model_bounds(case)
    assert len(rows) == 1
    r = rows[0]
    spec = BRAIN_TASKS["brain_compliance_assist"]
    assert r["purpose"] == "compliance_assistance" and r["sent"] is False
    assert r["attempts_max"] == spec.repair_budget + 1
    assert r["output_units_max"] == spec.max_output_units * r["attempts_max"]
    assert r["input_units_max"] > len(case.evaluator.model_tasks[0].input["text"])
    assert r["worst_case_microcredits"] is None and r["worst_case_status"].startswith("UNKNOWN")
    assert r["indicative_status"] == "DOCS_READ_UNVERIFIED"


# ---- synthetic media helpers --------------------------------------------------------------------------------------
def test_synthetic_media_is_read_by_the_real_inspector():
    info = inspect_bytes(ce.synth_png(64, 48))
    assert (info.format, info.width, info.height, info.aspect) == ("png", 64, 48, "4:3")
    wav = inspect_bytes(ce.synth_wav(ce.MediaSynth(kind="wav", seconds=0.5, sample_rate_hz=48000, level_dbfs=-6.0,
                                                   clipped_ratio=0.02)))
    assert wav.audio_codec == "pcm_s16le" and wav.duration_ms == 500
    assert wav.audio_stats is not None and wav.audio_stats["clipped_ratio"] > 0
    assert ce.MediaRulesRef(youtube="short_video").youtube == "short_video"
    with pytest.raises(ValueError, match="exactly one"):
        ce.MediaRulesRef(youtube="short_video", voiceover=True)
