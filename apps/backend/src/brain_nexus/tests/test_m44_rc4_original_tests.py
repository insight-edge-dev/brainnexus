"""Mission 44: RC4 original tests, each one run with its own situation against the real handlers (pure: no database, no
provider). The ID stands in the test's name; ``tools/sandbox/rc4_requirements_m38.py`` (DIRECT_TESTS) reads it from there.
A pass is sandbox evidence for that behaviour only: the linked capabilities and the human gates keep their own status."""

from __future__ import annotations

import pytest

from brain_nexus.agents.central_brain import skills_cockpit as sc
from brain_nexus.agents.central_brain import skills_evidence as se
from brain_nexus.agents.central_brain import skills_recovery as sr
from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.tests import test_cb_analytics_skills as W
from brain_nexus.tests import test_cb_b8e_capabilities as J
from brain_nexus.tests import test_cb_cockpit_skills as C
from brain_nexus.tests import test_cb_evidence_skills as E
from brain_nexus.tests import test_cb_recovery_skills as R
from brain_nexus.tests.test_cb_analytics_skills import reg  # noqa: F401 - fixture


def test_t011_a_channel_without_impressions_says_so_with_the_reason(reg):  # noqa: F811
    req = W._req(observations=[
        W.obs("v", metric="views", value=80), W.obs("f", metric="followers", value=12),
        W.obs("i", metric="impressions", value=None, missing_reason="WhatsApp does not show impressions to this account")])
    plan, prior, held = W._chain(reg, req)
    assert held is None
    res = W.ap.finalize_analytics(W.FakeBrain(), W._row(req), plan, prior)[1]["result"]
    facts = {f["metric"]: f for f in res["facts"]}
    assert facts["impressions"]["value"] is None and facts["impressions"]["status"] == "MISSING"
    assert "does not show impressions" in facts["impressions"]["missing_reason"]
    assert (facts["views"]["value"], facts["followers"]["value"]) == (80, 12) and set(facts) == {"views", "followers", "impressions"}
    row = next(r for r in prior["s1"]["rows"] if r["channel_id"] == W.WA)
    assert row["status"] == "AUTHORIZED" and row["reason"]  # the permission stands next to the numbers


def test_t013_no_permitted_route_means_no_collection_at_all():
    off = {"policy_rules": ({"rule": "platform_disabled", "platform": "youtube"},), "policy_version": 3}
    for method in se.METHODS:  # automated, export, reading, report, independent source
        r = E._perm(method=method, **off)
        assert r.status is ResultStatus.HELD and r.output.decision == "BLOCK", method
        assert r.output.instruction is None and r.warnings
        with pytest.raises(PermissionError):  # and no evidence can be filed under it
            E._evidence(r.output)


def test_t049_an_unsupported_cta_placement_gets_an_approved_route_or_no_cta():
    base = {"label": "Watch the full guide", "url": "https://own.example/g", "video_format": "short",
            "account_feature_eligible": True}
    run = lambda ctas: {r["cta_id"]: r for r in J._h("C060", {  # noqa: E731
        "scope": J.SCOPE, "matched_cta_ids": [c["cta_id"] for c in ctas], "allowed_hosts": ["own.example"], "ctas": ctas,
        "prior_sha256": None}).rows}
    end = {"cta_id": "end", **base, "surface": "end_screen"}
    both = run([end, {"cta_id": "rel", **base, "surface": "related_video"}])
    assert both["end"]["qa"] == "FAIL" and any("Shorts link limitation" in p for p in both["end"]["problems"])
    assert both["end"]["route"] == "related_video" and both["rel"]["route"] == "related_video"
    assert run([end])["end"]["route"] == "no_cta"
    refused = run([end, {"cta_id": "rel", **base, "surface": "related_video", "account_feature_eligible": False}])
    assert {r["route"] for r in refused.values()} == {"no_cta"}  # a refused route is never the way out
    assert all(r["placed"] is False for r in both.values())


def test_t050_every_metric_keeps_its_definition_and_nothing_is_added_up(reg):  # noqa: F811
    req = W._req(observations=[
        W.obs("wv", metric="views", value=100), W.obs("wf", metric="followers", value=40),
        W.obs("yv", platform="youtube", channel=W.YT, metric="views", value=300),
        W.obs("ys", platform="youtube", channel=W.YT, metric="subscribers", value=50),
        W.obs("yi", platform="youtube", channel=W.YT, metric="impressions", value=900, definition_version=2)])
    plan, prior, held = W._chain(reg, req)
    assert held is None
    view, facts = prior["s6"], prior["s3"]["facts"]
    assert view["totals"] is None and view["ranking"] is None  # no people counted across platforms
    assert {(f["platform"], f["metric"], f["value"]) for f in facts} == {
        ("whatsapp", "views", 100), ("whatsapp", "followers", 40), ("youtube", "views", 300), ("youtube", "subscribers", 50),
        ("youtube", "impressions", 900)}
    assert all(f["window_start_at"] and f["window_end_at"] and f["measure_class"] == "native" for f in facts)
    defs = {d["metric"]: d["definition_versions"] for d in prior["s3"]["definitions"]}
    assert defs["impressions"] == [2] and defs["views"] == [1]


def test_t053_a_late_correction_is_a_new_version_next_to_the_old_one():
    first = W._facts(W._raw([W.obs("v", value=100, observed_at="2026-12-09T00:00:00.000Z")]))
    both = W._facts(W._raw([W.obs("v", value=100, observed_at="2026-12-09T00:00:00.000Z"),
                            W.obs("v2", value=130, revision_of="v", observed_at="2026-12-15T00:00:00.000Z")]))
    old, new = both.facts
    assert (new.version, new.supersedes, new.observed_at) == (2, old.fact_id, "2026-12-15T00:00:00.000Z")
    quality = {q.fact_id: q for q in W._quality(both).per_fact}
    assert quality[new.fact_id].usable and not quality[old.fact_id].usable  # the report uses the corrected number
    assert first.facts[0] == old  # the earlier report can be made again, value and fact id unchanged


def test_t058_unlike_periods_and_changed_definitions_are_never_compared():
    now = W._fact("c", 150, W.W0, W.W1)
    unlike = W._signal([W._source(W.S1, facts=[now]), W._source(W.S2, facts=[
        W._fact("p", 200, "2026-11-28T00:00:00.000Z", W.C1)])]).output
    assert unlike.signals[0]["kind"] == "LEVEL_ONLY" and unlike.signals[0]["change_pct"] is None
    formats = W._signal([W._source(W.S1, facts=[{**now, "segment": "short"}]), W._source(W.S2, facts=[
        {**W._fact("p", 200, W.C0, W.C1), "segment": "long"}])]).output
    assert {(s["segment"], s["kind"]) for s in formats.signals} == {("short", "LEVEL_ONLY"), ("long", "LEVEL_ONLY")}
    changed = W._signal([W._source(W.S1, facts=[now]), W._source(W.S2, facts=[W._fact("p", 200, W.C0, W.C1, dv=2)])]).output
    assert changed.data_status == "INSTRUMENT_AUDIT_REQUIRED" and changed.audit_reasons and not changed.signals


def _before_after(**metrics):
    """Two approved reports: {metric: (before, after)}."""
    pair = lambda i, s, e: [W._fact(f"{m}-{i}", v[i], s, e, metric=m) for m, v in metrics.items()]  # noqa: E731
    return [W._source(W.S1, facts=pair(1, W.W0, W.W1)), W._source(W.S2, facts=pair(0, W.C0, W.C1))]


def test_t059_a_guardrail_that_gets_worse_stops_the_winning_variant(reg):  # noqa: F811
    req, (plan, prior, held) = W._w18_chain(reg, _before_after(
        click_through_rate=(4.0, 6.0), retention_rate=(55.0, 41.0), corrections=(0, 2)))
    assert held is None and {g["metric"] for g in prior["s1"]["guardrails"]} == {"retention_rate", "corrections"}
    assert prior["s3"]["recommendation"]["action"] == "hold_and_revert"
    assert prior["s4"]["status"] == "NOT_PLANNED" and prior["s5"]["variants"] == []
    rec = prior["s6"]
    assert rec["outcome"] == "GUARDRAIL_BREACH" and rec["rule_promotion"] is False and len(rec["guardrail_breaches"]) == 2
    status, fields, _ = W.ap.finalize_analytics(W.FakeBrain(), W._row(req), plan, prior)
    assert status == "AWAITING_APPROVAL" and fields["result"]["experiment_record"]["outcome"] == "GUARDRAIL_BREACH"
    # looking at the click rate alone does not hide it; a small move and a fall without a gain are no breach
    alone = W._signal(_before_after(click_through_rate=(4.0, 6.0), retention_rate=(55.0, 41.0)), metric="click_through_rate")
    assert [g["metric"] for g in alone.output.guardrails] == ["retention_rate"]
    assert W._signal(_before_after(click_through_rate=(4.0, 6.0), retention_rate=(55.0, 54.0))).output.guardrails == ()
    assert W._signal(_before_after(click_through_rate=(4.0, 3.0), retention_rate=(55.0, 41.0))).output.guardrails == ()


def _event(run: str, seq: int, at: str, to: str | None = None) -> dict:
    return {"execution_id": run, "brand_id": C.B, "workflow_id": "W12", "seq": seq, "kind": "transition", "to_status": to,
            "step_id": None, "role_id": None, "capability_id": None, "created_at": at}


def test_t064_late_events_are_ordered_and_a_silent_run_is_marked():
    c = C._collected()
    events = [_event("live", 7, "2026-12-19T11:55:00.000Z", "RUNNING"), _event("lost", 3, "2026-12-19T10:00:00.000Z", "RUNNING"),
              _event("live", 5, "2026-12-19T11:50:00.000Z", "PLANNED"), _event("done", 9, "2026-12-19T09:00:00.000Z", "HELD"),
              _event("live", 6, "2026-12-19T11:50:00.000Z", None), _event("lost", 2, "2026-12-19T09:59:00.000Z", "PLANNED")]
    out = C._run("A45", scope=C._scope(), events=events, sources=c["sources"], as_of=C.AS_OF).output
    assert [i["event_ref"] for i in out.items] == ["live:7", "live:6", "live:5", "lost:3", "lost:2", "done:9"]
    assert all(i["created_at"] and i["recorded"] for i in out.items)
    assert [(t["execution_id"], t["last_status"], t["silent_for_s"]) for t in out.silent_traces] == [("lost", "RUNNING", 7200)]
    assert "progress unknown" in out.silent_traces[0]["label"] and out.live_nodes == ()
    down = sc.activity_view(C._scope(), events, C._collected(events_readable=False)["sources"], C.AS_OF)
    assert down["silent_traces"] == [] and down["items"] == []


def test_t066_native_views_and_first_party_outcomes_stay_apart_and_are_counted_once():
    a = W._accept([W.ev("c1"), W.ev("o1", "verified_outcome"), W.ev("o1", "verified_outcome")])
    f = W.sat.event_facts(W.FakeRT({"telemetry"}), W.sat.EventFactInput(scope=W.SCOPE, as_of=W.AS_OF, acceptance=a)).output
    fun = W.sat.funnel_records(W.FakeRT({"schema validation"}), W.sat.FunnelInput(
        scope=W.SCOPE, window={"start_at": W.W0, "end_at": W.W1}, comparison=None, events=f,
        native_observations=[W.obs("n1"), W.obs("n2", metric="impressions", value=None)])).output
    assert f.replays_ignored == 1 and fun.funnels[0]["counts"]["verified_outcome"] == 1
    assert all(x.measure_class == "first_party" for x in fun.facts) and not {"views", "impressions"} & {x.metric for x in fun.facts}
    native = {x["metric"]: x for x in fun.native_context}
    assert native["views"]["kept_separate"] is True and native["impressions"]["value"] is None  # missing, not zero


def test_t080_a_transient_error_ends_in_the_dead_letter_record_and_a_permanent_one_is_not_tried_again():
    mine = R._hist(R.SELF, "2026-12-19T12:00:00.000Z", status="RECEIVED")
    tried = [R._hist(f"4444444{i}-4444-4444-8444-444444444444", f"2026-12-19T10:0{i}:00.000Z",
                     key=sr.event_key(R.SUBJ, "worker_failure", f"ev-{i}", 9), disposition="RETRY_PROPOSED")
             for i in range(sr.MAX_RECOVERY_RETRIES)]
    assert R._disp()[2].disposition == "RETRY_PROPOSED" and R._disp()[2].schedule_s
    sub = R._subject()
    c, cp, d = R._disp(sub, history=[mine, *tried], event_ref="ev-9")
    assert d.disposition == "DEAD_LETTER" and d.schedule_s == ()
    p = R._plan(sub, c, cp, d, R._rec(sub, d), event_ref="ev-9")
    assert p.resume_allowed is False and p.new_idempotency_key is None
    rep = sr.incident_report(R.FakeRT({"incident investigation", "read-only trace review"}), sr.IncidentInput(
        scope=R.SCOPE, as_of=R.AS_OF, request=R._request(event_ref="ev-9"), subject=sub, claim=c, checkpoint=cp, disposition=d,
        reconciliation=R._rec(sub, d), plan=p, watchdog=R.OK_WD, reviewer_role="A44", proposer_roles=("A47",))).output
    todo = rep.corrective_actions[0]  # the error and who has to act on it are visible
    assert "dead-letter" in todo["action"] and todo["owner_role"] == "ops_owner" and todo["requires_human"]
    assert sub["failure_class"] in rep.summary and rep.severity == "high"
    broken = R._subject(cls="OUTPUT_INVALID", status="HELD", transitions=R._transitions("HELD"))
    _, _, perm = R._disp(broken)
    assert perm.disposition == "BLOCKED" and perm.category == "permanent" and perm.schedule_s == ()
