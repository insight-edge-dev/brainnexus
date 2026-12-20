"""Echoed request timestamps leave the API in the wire form (Batch 7 integration).

W04 manual evidence accepts ``observed_at`` as YYYY-MM-DDTHH:MM[:SS]Z; the execution view echoes the stored request,
and the frontend wire contract requires YYYY-MM-DDTHH:MM:SS.mmmZ on every ``*_at`` key (the /runs page refused the
whole list). Same instant, canonical form; other strings are untouched."""
from brain_nexus.sandbox.models import _canonical_echo_ts


def test_echoed_at_keys_are_canonical_and_other_values_untouched():
    obj = {"manual_evidence": {"observations": [{"observed_at": "2026-12-19T10:00Z", "window_start": "2026-12-18"},
                                                {"observed_at": "2026-12-19T10:00:05Z"},
                                                {"observed_at": "2026-12-19T10:00:05.123456Z"},
                                                {"observed_at": "2026-12-19T10:00:05.120Z"}]},
           "objective": "Topic 2026-12-19T10:00Z", "note_at": "not a timestamp"}
    out = _canonical_echo_ts(obj)
    assert [o["observed_at"] for o in out["manual_evidence"]["observations"]] == [
        "2026-12-19T10:00:00.000Z", "2026-12-19T10:00:05.000Z", "2026-12-19T10:00:05.123Z", "2026-12-19T10:00:05.120Z"]
    assert out["objective"] == obj["objective"] and out["note_at"] == "not a timestamp"
    assert out["manual_evidence"]["observations"][0]["window_start"] == "2026-12-18"



def test_execution_view_canonicalises_result_and_step_payloads():
    from brain_nexus.sandbox.models import BrainExecutionOut
    ts = "2026-12-20T09:00:00.000Z"
    out = BrainExecutionOut(
        execution_id="e", status="HELD", brand_id="b", property_id=None, correlation_id="c", temporal_workflow_id="t",
        spec_workflow_id="W04", objective={}, intent=None, sanitization_notes=[], context=None, plan=None,
        steps=[{"output": {"entries": [{"provenance": {"observed_at": "2026-12-19T10:00Z"}}]}}],
        result={"entries": [{"provenance": {"observed_at": "2026-12-19T10:00:05Z"}}]},
        failure=None, approval_id=None, events=[], created_at=ts, updated_at=ts)
    assert out.steps[0]["output"]["entries"][0]["provenance"]["observed_at"] == "2026-12-19T10:00:00.000Z"
    assert out.result["entries"][0]["provenance"]["observed_at"] == "2026-12-19T10:00:05.000Z"
