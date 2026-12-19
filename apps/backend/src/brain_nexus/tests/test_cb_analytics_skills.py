"""Central Brain W16 (native metrics collection and data quality), W17 (first-party attribution and conversion
reporting) and W18 (performance diagnostics and controlled optimization): every step handler and gate, the
planner's step pins, the full chain through the step input builder and finalize against a fake brain.
Pure tests (no Postgres, no Temporal, no network, no provider)."""

from __future__ import annotations

from contextlib import contextmanager

import pytest
from pydantic import ValidationError

from brain_nexus.agents.central_brain import analytics_pipeline as ap
from brain_nexus.agents.central_brain import skills_analytics as sa
from brain_nexus.agents.central_brain.contracts import (
    AnalyticsParams,
    ContextItem,
    ContextStatus,
    ExecutionContext,
    ObjectiveRequest,
    ResultStatus,
    StepDisposition,
    Trust,
)
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.planner import STEP_CAPABILITY, Planner, validate_plan
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.core.contracts import Scope
from brain_nexus.prompt_registry.snapshot import pinned_snapshot
from brain_nexus.sandbox.service import channels_for_brand

AS_OF = "2026-12-19T12:00:00.000Z"
T, B = "tenant-a", "brand-a8"
SELF = "22222222-2222-4222-8222-222222222222"
OTHER = "33333333-3333-4333-8333-333333333333"
SCOPE = {"tenant_id": T, "brand_id": B, "property_id": None}
W0, W1 = "2026-12-01T00:00:00.000Z", "2026-12-08T00:00:00.000Z"
WA, YT, WEB = f"{B}-whatsapp-1", f"{B}-youtube-1", f"{B}-website"
CHANNELS = [{"channel_id": c["channel_id"], "platform": c["platform"], "state": c["state"]}
            for c in channels_for_brand(B)]


class FakeRT:
    def __init__(self, tools):
        self.tools, self.used = set(tools), []

    def use_tool(self, name):
        if name not in self.tools:
            raise PermissionError(name)
        self.used.append(name)

    def generate(self, prompt):
        raise AssertionError("no provider use expected in analytics")


@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


def obs(oid="o1", platform="whatsapp", channel=WA, metric="views", value=120.0, unit="count", source="recorded_export",
        **over):
    base = {"observation_id": oid, "platform": platform, "channel_id": channel, "metric": metric, "value": value,
            "unit": unit, "measure_class": "first_party" if platform == "website" else "native",
            "window_start_at": W0, "window_end_at": W1, "observed_at": "2026-12-09T00:00:00.000Z",
            "source": source, "evidence_ref": f"export:{oid}", "synthetic": source == "synthetic",
            "missing_reason": None if value is not None else "not exposed for this channel", "revision_of": None,
            "definition_version": 1}
    base.update(over)
    return base


def _params(workflow="W16", **over):
    base = {"workflow": workflow, "trigger": {"W16": "manual_import", "W17": "verified_outcome",
                                              "W18": "completed_content_cycle"}[workflow]}
    if workflow != "W18":
        base.update(window_start_at=W0, window_end_at=W1)
    base.update(over)
    return AnalyticsParams(**base)


def _req(workflow="W16", **over):
    return ObjectiveRequest(objective=f"Analytics {workflow} for brand {B}", brand_id=B, platform="analytics",
                            channel_id="analytics", format=workflow.lower(), analytics=_params(workflow, **over))


def _ctx(req, seen=None, sources=None, policy=None, risk=None):
    items = [
        ContextItem(key="channel", status=ContextStatus.AVAILABLE, value={"channels": []}, source="config",
                    trust=Trust.SYSTEM),
        ContextItem(key="brand_policy", status=ContextStatus.AVAILABLE, value=policy or {"version": 0, "rules": []},
                    source="db", trust=Trust.SYSTEM),
        ContextItem(key="analytics_request", status=ContextStatus.AVAILABLE, value=ap.request_fact(req),
                    source="request", trust=Trust.UNTRUSTED),
        ContextItem(key="as_of", status=ContextStatus.AVAILABLE, value={"utc": AS_OF}, source="clock",
                    trust=Trust.SYSTEM),
        ContextItem(key="analytics_channels", status=ContextStatus.AVAILABLE, value=CHANNELS, source="config",
                    trust=Trust.SYSTEM),
        ContextItem(key="analytics_seen", status=ContextStatus.AVAILABLE, value=seen or {}, source="db",
                    trust=Trust.SYSTEM),
    ]
    if sources is not None:
        items.append(ContextItem(key="analytics_sources", status=ContextStatus.AVAILABLE, value=sources, source="db",
                                 trust=Trust.SYSTEM))
    if risk:
        items.append(ContextItem(key="property", status=ContextStatus.AVAILABLE,
                                 value={"property_id": "p", "slug": "p", "risk_class": risk}, source="db",
                                 trust=Trust.SYSTEM))
    return ExecutionContext(context_version="c" * 64, scope=Scope(tenant_id=T, brand_id=B, property_id=None),
                            actor_id="user:analyst", items=tuple(items), missing=(), policies=())


def _chain(reg, req, **ctx_over):
    ctx = _ctx(req, **ctx_over)
    plan = Planner(reg).plan(normalize(req), ctx)
    prior: dict = {}
    for s in plan.steps:
        impl = reg.implementation(s.role_id, s.capability_id, plan.workflow_id)
        inputs = ap.step_inputs(plan, s, ctx, prior, SELF)
        rt = FakeRT(impl.tools)
        res = impl.handler(rt, impl.input_model.model_validate(inputs))
        assert set(rt.used) <= set(s.allowed_tools)
        prior[s.step_id] = impl.output_model.model_validate(res.output.model_dump(mode="json")).model_dump(mode="json")
        if res.status is ResultStatus.HELD:
            return plan, prior, res
    return plan, prior, None


class FakeConn:
    def __init__(self, log):
        self.log = log

    def execute(self, stmt, params=None):
        self.log.append(params)


class FakeBrain:
    def __init__(self):
        self.inserts: list = []
        log = self.inserts

        class DB:
            @contextmanager
            def scoped(self, t, b=None):
                yield FakeConn(log)

        self.db = DB()


ROW = {"execution_id": SELF, "tenant_id": T, "brand_id": B, "correlation_id": "c", "property_id": None,
       "actor_id": "user:analyst"}


def _row(req):
    return {**ROW, "objective": req.model_dump(mode="json")}


def _run(fn, role, cap, model, **kw):
    impl = next(i for i in IMPLEMENTATIONS if (i.role_id, i.capability_id) == (role, cap) and fn is i.handler)
    return fn(FakeRT(impl.tools), model(**kw))


# ---- contract ------------------------------------------------------------------------------------------
def test_analytics_params_are_honest_about_source_and_missing_data():
    with pytest.raises(ValidationError):  # synthetic flag must match the source
        _params(observations=[obs(source="synthetic", synthetic=False)])
    with pytest.raises(ValidationError):  # recorded data cannot claim to be synthetic either
        _params(observations=[obs(synthetic=True)])
    with pytest.raises(ValidationError):  # a missing value needs its reason; zero is not "missing"
        _params(observations=[obs(value=None, missing_reason=None)])
    with pytest.raises(ValidationError):  # evidence reference required
        _params(observations=[{k: v for k, v in obs().items() if k != "evidence_ref"}])
    with pytest.raises(ValidationError):  # W18 names approved runs only, no raw data
        _params("W18", source_execution_ids=[OTHER], observations=[obs()])
    with pytest.raises(ValidationError):
        _params("W16", trigger="metric_anomaly")
    with pytest.raises(ValidationError):  # platform 'analytics' is exactly for analytics requests
        ObjectiveRequest(objective="x analytics", brand_id=B, platform="whatsapp", channel_id=WA,
                         analytics=_params())
    assert _params(observations=[obs(value=None)]).observations[0].value is None


# ---- W16 planning --------------------------------------------------------------------------------------
def test_w16_plan_routes_six_steps_with_pins(reg):
    req = _req(observations=[obs()])
    obj = normalize(req)
    assert obj.intent.intent.value == "METRICS_COLLECTION"
    plan = Planner(reg).plan(obj, _ctx(req))
    assert plan.workflow_id == "W16" and validate_plan(plan, reg).valid
    got = [(s.role_id, s.capability_id) for s in plan.steps]
    assert got == [("A42", "C046"), ("A45", "C045"), ("A38", "C048"), ("A09", "C047"), ("A48", "C035"),
                   ("A37", "C050")]
    assert all(s.disposition is StepDisposition.EXECUTE and s.max_units == 0 for s in plan.steps)
    assert STEP_CAPABILITY[("W16", 1)] == "C046" and STEP_CAPABILITY[("W16", 3)] == "C048"
    # without the pin A38 would prefer C127 (first-party exact label); on a WhatsApp plan C103
    s3 = plan.steps[2].routing
    assert {"C127", "C103", "C062"} <= {r.capability_id for r in s3.rejected}
    assert plan.steps[0].routing.capability_id == "C046"  # A42 would otherwise route to C037 (lowest ID)
    assert "authorized native analytics connector" not in plan.steps[2].allowed_tools  # never a live connector
    assert plan.approval.required and plan.approval.approver_role == "sandbox_approver"


# ---- W16 steps -----------------------------------------------------------------------------------------
def _matrix(requested=(), disabled=(), channels=CHANNELS):
    return sa.entitlement_matrix(FakeRT({"rule registry", "access checks"}), sa.EntitlementInput(
        scope=SCOPE, as_of=AS_OF, channels=channels, disabled_platforms=disabled, requested=requested)).output


def test_w16_entitlement_matrix_scope_telegram_and_ai_scores():
    m = _matrix([{"platform": "whatsapp", "channel_id": WA, "metric": "views"},
                 {"platform": "whatsapp", "channel_id": WA, "metric": "quality_score"},
                 {"platform": "whatsapp", "channel_id": WA, "metric": "vibes"}], disabled=("youtube",))
    rows = {r.channel_id: r for r in m.rows}
    assert rows[WA].status == "AUTHORIZED" and rows[WA].memory_eligible
    assert rows[YT].status == "DISABLED_BY_POLICY" and rows[YT].allowed_sources == ()
    assert rows[WEB].status == "FIRST_PARTY_MANUAL_ONLY" and "recorded_export" not in rows[WEB].allowed_sources
    assert rows[f"{B}-telegram"].status == "NOT_AUTHORIZED" and "reporting-only" in rows[f"{B}-telegram"].reason
    tg = sa.entitlement_row(sa.ChannelRef(channel_id="tg", platform="telegram", state="PLANNING_SCOPE_LIVE_OFF"), set())
    assert tg.status == "REPORTING_ONLY" and tg.memory_eligible is False  # even when enabled: reporting only
    rules = {r.metric: r.status for r in m.metrics}
    assert rules == {"views": "DEFINED", "quality_score": "AI_SCORE_NOT_ALLOWED", "vibes": "UNSUPPORTED"}
    assert sa.sealed_ok(m.model_dump(mode="json"))


def _raw(observations, seen=(), matrix=None):
    m = matrix or _matrix([{"platform": o["platform"], "channel_id": o["channel_id"], "metric": o["metric"]}
                           for o in observations])
    return sa.raw_observations(FakeRT({"telemetry", "queue and resource monitoring"}), sa.RawInput(
        scope=SCOPE, as_of=AS_OF, window={"start_at": W0, "end_at": W1}, observations=observations,
        seen_observation_ids=seen, matrix=m)).output


def test_w16_raw_quarantines_parser_errors_replays_and_unauthorized():
    raw = _raw([obs("ok"), obs("frac", value=1.5), obs("pct", metric="click_through_rate", unit="percent", value=140),
                obs("dim", metric="watch_time", unit="count", value=3), obs("late", window_end_at="2026-12-20T00:00:00.000Z"),
                obs("dup"), obs("dup"), obs("old"), obs("ig", platform="instagram", channel=f"{B}-instagram"),
                obs("web", platform="website", channel=WEB, metric="qualified_visits"),
                obs("webm", platform="website", channel=WEB, metric="qualified_visits", source="manual_evidence"),
                obs("ai", metric="quality_score", unit="percent", value=50),
                obs("foreign", channel="brand-zz-whatsapp-1"), obs("miss", value=None)], seen=("old",))
    st = {r.observation.observation_id + ("#2" if i == 6 else ""): (r.status, r.reasons) for i, r in enumerate(raw.records)}
    assert st["ok"][0] == "ACCEPTED" and st["miss"][0] == "ACCEPTED"  # missing is kept (as MISSING), not dropped
    for k, frag in (("frac", "whole number"), ("pct", "exceed 100"), ("dim", "does not match"),
                    ("late", "outside the reporting window"), ("dup#2", "replayed"), ("old", "replayed"),
                    ("ig", "unauthorized"), ("web", "not permitted"), ("ai", "AI score"), ("foreign", "unauthorized")):
        assert st[k][0] == "QUARANTINED" and any(frag in x for x in st[k][1]), (k, st[k])
    assert st["dup"][0] == "ACCEPTED" and st["webm"][0] == "ACCEPTED"
    assert raw.accepted + raw.quarantined == len(raw.records)
    assert all(r.source_id == f"{r.observation.source}:{r.observation.evidence_ref}" for r in raw.records)


def test_w16_rate_limit_quarantines_overflow():
    many = [obs(f"o{i}") for i in range(sa.MAX_PER_CHANNEL + 3)]
    raw = _raw(many)
    assert raw.accepted == sa.MAX_PER_CHANNEL and raw.quarantined == 3
    assert all("rate limit" in r.reasons[0] for r in raw.records if r.status == "QUARANTINED")


def _facts(raw):
    return sa.metric_facts(FakeRT({"schema validation"}), sa.FactInput(scope=SCOPE, raw=raw)).output


def test_w16_facts_normalize_keep_classes_separate_and_version_revisions():
    raw = _raw([obs("v", value=100), obs("v2", value=110, revision_of="v"),
                obs("wt", metric="watch_time", unit="minutes", value=2.5),
                obs("ctr", metric="click_through_rate", unit="ratio", value=0.25),
                obs("er", metric="engagement_rate", unit="percent", value=4.0, measure_class="calculated"),
                obs("est", metric="reach", value=900, measure_class="estimated"),
                obs("unk", metric="vibes", value=1), obs("webn", platform="website", channel=WEB,
                                                           metric="qualified_visits", source="manual_evidence",
                                                           measure_class="native"),
                obs("m", metric="shares", value=None)])
    f = _facts(raw)
    by = {x.evidence_ref.split(":")[1]: x for x in f.facts}
    assert by["wt"].value == 150 and by["wt"].unit == "seconds"
    assert by["ctr"].value == 25 and by["ctr"].unit == "percent"
    assert by["v2"].version == 2 and by["v2"].supersedes == by["v"].fact_id and by["v"].version == 1  # both kept
    assert by["m"].status == "MISSING" and by["m"].value is None and by["m"].missing_reason
    assert f.by_class == {"native": 5, "first_party": 0, "calculated": 1, "estimated": 1}
    reasons = " ".join(e.reason for e in f.excluded)
    assert "unsupported metric vibes" in reasons and "never mixed" in reasons
    assert all(x.window_days == 7.0 for x in f.facts)


def _quality(facts, quarantined=0):
    return sa.quality_verdict(FakeRT({"source verification", "conflict registry"}), sa.QualityInput(
        scope=SCOPE, facts=facts, quarantined=quarantined)).output


def test_w16_quality_missing_never_zero_conflicts_and_verdicts():
    f = _facts(_raw([obs("a", value=10), obs("b", value=12, source="manual_evidence"), obs("m", metric="likes", value=None),
                     obs("s", metric="shares", value=3, source="synthetic"),
                     obs("d", metric="comments", value=1, definition_version=2), obs("d1", metric="comments",
                                                                                      value=1, channel=f"{B}-whatsapp-2")]))
    q = _quality(f)
    flags = {x.fact_id: x for x in q.per_fact}
    byref = {x.evidence_ref.split(":")[1]: x.fact_id for x in f.facts}
    assert any(fl.startswith("MISSING") for fl in flags[byref["m"]].flags) and not flags[byref["m"]].usable
    assert len(q.conflicts) == 1 and set(q.conflicts[0]["fact_ids"]) == {byref["a"], byref["b"]}
    assert "never averaged" in q.conflicts[0]["resolution"]
    assert not flags[byref["a"]].usable and not flags[byref["b"]].usable  # a conflict is not silently resolved
    assert q.measurement_changed and any("DEFINITION_CHANGED" in fl for fl in flags[byref["d"]].flags)
    assert q.verdict == "SUFFICIENT" and q.missing == 1
    syn = _quality(_facts(_raw([obs("s", source="synthetic")])))
    assert syn.verdict == "SYNTHETIC_ONLY" and syn.usable_recorded == 0
    none = _quality(_facts(_raw([obs("m", value=None)])))
    assert none.verdict == "INSUFFICIENT_EVIDENCE" and "insufficient evidence" in none.annotations[0]


def test_w16_snapshot_isolates_restricted_and_synthetic_from_memory():
    observations = [obs("a"), obs("s", metric="likes", source="synthetic"),
                    obs("w", platform="website", channel=WEB, metric="qualified_visits", source="manual_evidence")]
    m = _matrix([{"platform": o["platform"], "channel_id": o["channel_id"], "metric": o["metric"]} for o in observations])
    raw = _raw(observations, matrix=m)
    f = _facts(raw)
    q = _quality(f)
    snap = sa.metric_snapshot(FakeRT({"versioned memory store"}), sa.SnapshotInput(
        scope=SCOPE, as_of=AS_OF, matrix=m, raw=raw, facts=f, quality=q)).output
    byref = {x.evidence_ref.split(":")[1]: x.fact_id for x in f.facts}
    assert snap.memory_eligible_fact_ids == (byref["a"],)  # synthetic and first-party (pending scope) excluded
    assert byref["w"] in snap.restricted_fact_ids and snap.memory_write == "NONE" and snap.cross_brand is False
    assert all(l["source_id"] for l in snap.lineage)


def test_w16_chain_and_finalize(reg):
    req = _req(observations=[obs("a"), obs("b", channel=YT, platform="youtube", metric="subscribers", value=50),
                             obs("m", metric="likes", value=None), obs("q", metric="quality_score", unit="percent",
                                                                        value=9)])
    plan, prior, held = _chain(reg, req)
    assert held is None and len(prior) == 6
    view = prior["s6"]
    assert view["ranking"] is None and view["totals"] is None and view["decision"] == "HOLD_FOR_HUMAN_APPROVAL"
    assert {p["platform"] for p in view["platforms"]} == {"whatsapp", "youtube"}
    brain = FakeBrain()
    st, fields, detail = ap.finalize_analytics(brain, _row(req), plan, prior)
    res = fields["result"]
    assert st == "AWAITING_APPROVAL" and res["verdict"] == "SUFFICIENT" and res["applied"] is False
    assert res["published"] is False and res["synthetic"] is True and len(res["quarantined"]) == 1
    missing = next(f for f in res["facts"] if f["metric"] == "likes")
    assert missing["value"] is None and missing["status"] == "MISSING"  # never 0
    ins = brain.inserts[0]
    assert ins["au"] == "user:analyst" and ins["h"] == res["payload_sha256"]
    tampered = {**prior, "s3": {**prior["s3"], "by_class": {"native": 99}}}
    st2, f2, _ = ap.finalize_analytics(FakeBrain(), _row(req), plan, tampered)
    assert st2 == "HELD" and "hash chain" in f2["failure"]["message"]


def test_w16_no_observations_is_insufficient_evidence(reg):
    for req in (_req(), _req(observations=[obs("m", value=None)])):
        plan, prior, held = _chain(reg, req)
        assert held is None and prior["s6"]["insufficient_evidence"] is True
        brain = FakeBrain()
        st, fields, _ = ap.finalize_analytics(brain, _row(req), plan, prior)
        assert st == "HELD" and fields["failure"]["code"] == "INSUFFICIENT_EVIDENCE"
        assert fields["result"]["insufficient_evidence"] is True and brain.inserts == []  # nothing to approve
        assert "INSUFFICIENT EVIDENCE" in fields["result"]["payload"]


def test_w16_replay_across_runs_excludes_the_current_execution(reg):
    req = _req(observations=[obs("a")])
    _, prior, _ = _chain(reg, req, seen={SELF: ["a"]})  # the run's own record is not a replay
    assert prior["s2"]["accepted"] == 1
    _, prior2, _ = _chain(reg, req, seen={OTHER: ["a"]})
    assert prior2["s2"]["quarantined"] == 1 and prior2["s6"]["insufficient_evidence"] is True


def test_seen_from_rows_counts_live_runs_of_the_same_workflow():
    rows = [{"execution_id": OTHER, "status": "AWAITING_APPROVAL",
             "objective": {"analytics": {"workflow": "W16", "observations": [{"observation_id": "a"}]}}},
            {"execution_id": "x", "status": "FAILED",
             "objective": {"analytics": {"workflow": "W16", "observations": [{"observation_id": "b"}]}}},
            {"execution_id": "y", "status": "AWAITING_APPROVAL",
             "objective": {"analytics": {"workflow": "W17", "events": [{"event_id": "e"}]}}}]
    assert ap.seen_from_rows(rows, "W16") == {OTHER: ["a"]}
    assert ap.seen_from_rows(rows, "W17") == {"y": ["e"]}


# ---- W17 -----------------------------------------------------------------------------------------------
from brain_nexus.agents.central_brain import skills_attribution as sat  # noqa: E402
from brain_nexus.agents.central_brain import skills_optimization as so  # noqa: E402

C0, C1 = "2026-11-24T00:00:00.000Z", "2026-12-01T00:00:00.000Z"


def ev(eid="e1", kind="click", at="2026-12-02T10:00:00.000Z", tag="yt-short-7", source="manual_evidence", **over):
    base = {"event_id": eid, "kind": kind, "occurred_at": at, "source": source, "evidence_ref": f"manual:{eid}",
            "synthetic": source == "synthetic", "consent": "granted", "link_tag": tag, "origin_platform": "youtube",
            "content_ref": "short-7", "outcome_label": "newsletter signup" if kind == "verified_outcome" else None}
    base.update(over)
    return base


def _accept(events, comparison=None):
    return sat.accept_events(FakeRT({"consent registry", "event reconciler"}), sat.AcceptInput(
        scope=SCOPE, as_of=AS_OF, window={"start_at": W0, "end_at": W1}, comparison=comparison,
        events=events)).output


def test_w17_plan_routes_five_steps_with_pins(reg):
    req = _req("W17", events=[ev()])
    obj = normalize(req)
    assert obj.intent.intent.value == "ATTRIBUTION_REPORTING"
    plan = Planner(reg).plan(obj, _ctx(req))
    assert validate_plan(plan, reg).valid and plan.workflow_id == "W17"
    assert [(s.role_id, s.capability_id) for s in plan.steps] == [
        ("A36", "C125"), ("A45", "C045"), ("A38", "C127"), ("A36", "C126"), ("A37", "C050")]
    assert "authorized first-party analytics" not in plan.steps[0].allowed_tools  # scope PENDING: no tracking tool


def test_w17_accept_rejects_consent_identity_and_out_of_window():
    a = _accept([ev("ok"), ev("wd", consent="withdrawn"), ev("nc", consent="not_recorded"),
                 ev("pii", content_ref="jane.doe@example.com"), ev("tel", outcome_label="+44 20 7946 0958"),
                 ev("old", at="2026-10-01T00:00:00.000Z"), ev("fut", at="2026-12-07T00:00:00.000Z"),
                 ev("untagged", tag=None)])
    d = {x.event.event_id: x for x in a.decisions}
    assert d["ok"].decision == "ACCEPTED" and d["ok"].linked
    assert d["untagged"].decision == "ACCEPTED" and d["untagged"].linked is False  # explicitly unlinked
    for k, frag in (("wd", "consent withdrawn"), ("nc", "no recorded consent"), ("pii", "identity"),
                    ("tel", "identity"), ("old", "outside")):
        assert d[k].decision == "REJECTED" and any(frag in r for r in d[k].reasons), k
    assert d["fut"].decision == "ACCEPTED"  # inside the window and before as_of
    assert a.first_party_scope == "PENDING" and a.inferred is False
    with pytest.raises(ValidationError):  # no recorded_export for first-party events: scope is pending
        _params("W17", events=[ev(source="recorded_export")])
    with pytest.raises(ValidationError):  # events carry no identity field at all
        _params("W17", events=[{**ev(), "visitor_id": "v-1"}])


def test_w17_replayed_event_ids_are_ignored_with_audit():
    a = _accept([ev("e1"), ev("e1"), ev("e2"), ev("wd", consent="withdrawn")])
    f = sat.event_facts(FakeRT({"telemetry"}), sat.EventFactInput(scope=SCOPE, as_of=AS_OF, acceptance=a,
                                                                  seen_event_ids=("e2",))).output
    assert [x.event.event_id for x in f.facts] == ["e1"] and f.replays_ignored == 2
    kinds = sorted(x["kind"] for x in f.rejection_log)
    assert kinds == ["REJECTED", "REPLAY_IGNORED", "REPLAY_IGNORED"]


def _funnel(events, native=(), comparison=None):
    a = _accept(events, comparison)
    f = sat.event_facts(FakeRT({"telemetry"}), sat.EventFactInput(scope=SCOPE, as_of=AS_OF, acceptance=a)).output
    fun = sat.funnel_records(FakeRT({"schema validation"}), sat.FunnelInput(
        scope=SCOPE, window={"start_at": W0, "end_at": W1}, comparison=comparison, events=f,
        native_observations=native)).output
    return a, f, fun


def test_w17_funnel_keeps_native_separate_and_classes_apart():
    _, _, fun = _funnel([ev("c1"), ev("c2"), ev("v1", "qualified_visit"), ev("o1", "verified_outcome"),
                         ev("s1", source="synthetic")], native=[obs("n1")])
    groups = {(g["evidence_class"]): g for g in fun.funnels}
    assert groups["manual"]["counts"] == {"click": 2, "qualified_visit": 1, "verified_outcome": 1}
    assert groups["manual"]["calculated_ratios"]["qualified_visit_per_click"] == 0.5
    assert groups["synthetic"]["counts"]["click"] == 1 and groups["synthetic"]["synthetic"] is True
    assert fun.native_context[0]["kept_separate"] is True
    assert all(f.measure_class == "first_party" for f in fun.facts)  # the native view never enters the funnel
    assert not any(f.metric == "views" for f in fun.facts)


def test_w17_attribution_needs_tagged_evidence_and_states_correlation():
    a, f, fun = _funnel([ev("c1", at="2026-12-02T10:00:00.000Z"), ev("v1", "qualified_visit", at="2026-12-02T10:05:00.000Z"),
                         ev("o1", "verified_outcome", at="2026-12-02T11:00:00.000Z"),
                         ev("o2", "verified_outcome", tag=None, at="2026-12-03T11:00:00.000Z"),
                         ev("o3", "verified_outcome", tag="other-tag", at="2026-12-03T12:00:00.000Z"),
                         ev("o4", "verified_outcome", at="2026-12-01T09:00:00.000Z")])
    att = sat.attribution_record(FakeRT({"event reconciler", "consent registry"}), sat.AttributionInput(
        scope=SCOPE, events=f, funnel=fun)).output
    c = {x["outcome_event_id"]: x for x in att.claims}
    assert c["o1"]["status"] == "ATTRIBUTED_TAGGED_LINK" and c["o1"]["confidence"] == "medium"
    assert {e["event_id"] for e in c["o1"]["evidence"]} == {"c1", "o1"}
    assert c["o2"]["status"] == c["o3"]["status"] == c["o4"]["status"] == "UNATTRIBUTED"  # o4 precedes the click
    assert "not proof of causation" in c["o1"]["reason"] and "correlation" in att.causality
    assert "no person-level identity" in att.identity


def _report(events, comparison=None, as_of=AS_OF):
    a, f, fun = _funnel(events, comparison=comparison)
    att = sat.attribution_record(FakeRT({"event reconciler", "consent registry"}), sat.AttributionInput(
        scope=SCOPE, events=f, funnel=fun)).output
    return sat.outcome_report(FakeRT({"approved KPI dashboard"}), sat.OutcomeInput(
        scope=SCOPE, as_of=as_of, window={"start_at": W0, "end_at": W1}, comparison=comparison, funnel=fun,
        attribution=att)).output


def test_w17_comparison_only_between_like_fresh_periods():
    like = {"start_at": C0, "end_at": C1}
    evs = [ev("o1", "verified_outcome"), ev("p1", "verified_outcome", at="2026-11-25T00:00:00.000Z")]
    r = _report(evs, like)
    assert r.comparison["status"] == "COMPARABLE" and r.comparison["verified_outcomes"] == {"current": 1, "comparison": 1}
    assert r.financial_metrics is None and any("No cost" in s for s in r.statements)
    short = _report(evs + [ev("p2", "verified_outcome", at="2026-11-29T00:00:00.000Z")],
                    {"start_at": "2026-11-28T00:00:00.000Z", "end_at": C1})
    assert short.comparison["status"] == "NOT_COMPARABLE" and "length" in short.comparison["reasons"][0]
    mixed = _report([ev("o1", "verified_outcome"), ev("p1", "verified_outcome", at="2026-11-25T00:00:00.000Z",
                                                      source="synthetic")], like)
    assert mixed.comparison["status"] == "NOT_COMPARABLE" and any("evidence classes" in x for x in mixed.comparison["reasons"])
    assert "stale" in " ".join(sat.comparability(sa.Window(start_at=W0, end_at=W1), sa.Window(start_at=C0, end_at=C1),
                                                 "2027-03-01T00:00:00.000Z", {"manual"}, {"manual"})["reasons"])
    empty = _report([])
    assert empty.insufficient_evidence and empty.statements[0].startswith("INSUFFICIENT EVIDENCE")


def test_w17_chain_and_finalize(reg):
    req = _req("W17", events=[ev("c1"), ev("o1", "verified_outcome", at="2026-12-02T12:00:00.000Z"),
                              ev("wd", consent="withdrawn")], observations=[obs("n1")])
    plan, prior, held = _chain(reg, req)
    assert held is None and len(prior) == 5
    brain = FakeBrain()
    st, fields, _ = ap.finalize_analytics(brain, _row(req), plan, prior)
    res = fields["result"]
    assert st == "AWAITING_APPROVAL" and res["verdict"] == "SUFFICIENT" and res["applied"] is False
    assert res["attribution"][0]["status"] == "ATTRIBUTED_TAGGED_LINK" and brain.inserts[0]["au"] == "user:analyst"
    assert any(x["kind"] == "REJECTED" for x in res["rejection_log"])
    assert all(f["measure_class"] == "first_party" for f in res["facts"])
    st2, f2, _ = ap.finalize_analytics(FakeBrain(), _row(req), plan, {**prior, "s4": {**prior["s4"], "attributed": 9}})
    assert st2 == "HELD"
    req0 = _req("W17", events=[ev("wd", consent="withdrawn")])
    plan0, prior0, _ = _chain(reg, req0)
    st0, f0, _ = ap.finalize_analytics(FakeBrain(), _row(req0), plan0, prior0)
    assert st0 == "HELD" and f0["failure"]["code"] == "INSUFFICIENT_EVIDENCE"


# ---- W18 -----------------------------------------------------------------------------------------------
S1, S2 = "44444444-4444-4444-8444-444444444444", "55555555-5555-4555-8555-555555555555"


def _fact(fid, value, start, end, metric="views", syn=False, usable=True, dv=1, channel=WA):
    return {"fact_id": fid, "version": 1, "platform": "whatsapp", "channel_id": channel, "metric": metric,
            "value": value, "unit": "count", "status": "RECORDED", "missing_reason": None, "measure_class": "native",
            "evidence_class": "synthetic" if syn else "recorded", "synthetic": syn, "window_start_at": start,
            "window_end_at": end, "window_days": sa.window_days(start, end), "definition_version": dv,
            "evidence_ref": f"export:{fid}", "segment": None, "usable": usable}


def _source(eid=S1, decision="GO", approver="user:reviewer", requester="user:analyst", verdict="SUFFICIENT",
            facts=None, workflow="W16", changed=False, approved_sha="a" * 64):
    return {"execution_id": eid, "found": True, "workflow": workflow, "status": "AWAITING_APPROVAL",
            "approval_decision": decision, "approver_id": approver, "requester_id": requester,
            "payload_sha256": "a" * 64, "approved_sha256": approved_sha, "verdict": verdict,
            "measurement_changed": changed, "facts": facts if facts is not None else [_fact("f1", 100, W0, W1)],
            "window_start_at": W0, "window_end_at": W1}


def _signal(sources, metric=None):
    return so.diagnosed_signal(FakeRT({"schema validation"}), so.SignalInput(
        scope=SCOPE, as_of=AS_OF, requester_id="user:analyst", trigger="metric_anomaly", objective_metric=metric,
        sources=sources))


def test_w18_plan_routes_seven_steps_with_pins(reg):
    req = _req("W18", source_execution_ids=[S1])
    obj = normalize(req)
    assert obj.intent.intent.value == "PERFORMANCE_OPTIMIZATION"
    plan = Planner(reg).plan(obj, _ctx(req, sources=[_source()]))
    assert validate_plan(plan, reg).valid and plan.workflow_id == "W18"
    assert [(s.role_id, s.capability_id) for s in plan.steps] == [
        ("A38", "C048"), ("A37", "C050"), ("A04", "O04"), ("A39", "C049"), ("A35", "C044"), ("A40", "O40"),
        ("A48", "C035")]
    assert "exposure controls" not in plan.steps[3].allowed_tools and "link validator" not in plan.steps[4].allowed_tools
    assert {"C128"} <= {r.capability_id for r in plan.steps[3].routing.rejected}
    assert {"C121", "C060"} <= {r.capability_id for r in plan.steps[4].routing.rejected}


def test_w18_refuses_unapproved_self_approved_synthetic_and_insufficient_sources():
    cases = [(_source(decision="PENDING"), "not approved"), (_source(decision="REJECTED"), "not approved"),
             (_source(approver="user:analyst"), "self-approval"), (_source(verdict="SYNTHETIC_ONLY"), "synthetic-only"),
             (_source(verdict="INSUFFICIENT_EVIDENCE"), "insufficient"), (_source(workflow="W12"), "not a W16/W17"),
             (_source(approved_sha="b" * 64), "exact report hash"),
             ({**_source(), "found": False}, "not found")]
    for src, frag in cases:
        res = _signal([src])
        assert res.status is ResultStatus.HELD and res.output.decision == "REFUSED", frag
        assert any(frag in r for r in res.output.refusals), (frag, res.output.refusals)
    syn_fact = _signal([_source(facts=[_fact("s", 5, W0, W1, syn=True)])])  # synthetic facts in a "SUFFICIENT" run
    assert syn_fact.status is ResultStatus.HELD and "insufficient evidence" in syn_fact.output.refusals[0]


def test_w18_signal_compares_like_windows_and_audits_measurement_changes():
    prev = _fact("p", 200, C0, C1)
    cur = _fact("c", 150, W0, W1)
    res = _signal([_source(S1, facts=[cur]), _source(S2, facts=[prev])])
    s = res.output.signals[0]
    assert res.output.data_status == "COMPARABLE" and s["change_pct"] == -25.0 and s["previous_fact_id"] == "p"
    single = _signal([_source(facts=[cur])]).output
    assert single.data_status == "SINGLE_WINDOW" and single.signals[0]["kind"] == "LEVEL_ONLY"
    unlike = _signal([_source(S1, facts=[cur]), _source(S2, facts=[_fact("p", 200, "2026-11-28T00:00:00.000Z", C1)])])
    assert unlike.output.signals[0]["kind"] == "LEVEL_ONLY"  # a 3-day window is not compared with a 7-day one
    audit = _signal([_source(S1, facts=[cur]), _source(S2, facts=[_fact("p", 200, C0, C1, dv=2)])]).output
    assert audit.data_status == "INSTRUMENT_AUDIT_REQUIRED"
    zero = _signal([_source(S1, facts=[cur]), _source(S2, facts=[_fact("p", 0, C0, C1)])]).output
    assert zero.signals[0]["change_pct"] is None and "undefined" in zero.signals[0]["note"]
    assert _signal([_source(facts=[cur])], metric="likes").status is ResultStatus.HELD


def _w18_chain(reg, sources, risk=None):
    req = _req("W18", source_execution_ids=[s["execution_id"] for s in sources])
    return req, _chain(reg, req, sources=sources, risk=risk)


def test_w18_chain_and_finalize(reg):
    req, (plan, prior, held) = _w18_chain(reg, [_source(S1, facts=[_fact("c", 150, W0, W1)]),
                                                _source(S2, facts=[_fact("p", 200, C0, C1)])])
    assert held is None and len(prior) == 7
    hyp = prior["s2"]["items"]
    assert len(hyp) >= 2 and all(h["status"] == "UNTESTED" for h in hyp) and prior["s2"]["cause_claimed"] is False
    assert prior["s3"]["recommendation"]["action"] == "bounded_experiment" and len(prior["s3"]["alternatives"]) == 2
    assert prior["s4"]["status"] == "PROPOSED_PENDING_APPROVAL" and prior["s4"]["simultaneous_changes"] == 1
    assert "paid promotion or traffic purchase" in prior["s4"]["prohibited"]
    assert all(v["applied"] is False for v in prior["s5"]["variants"]) and prior["s5"]["traffic_purchase"] is False
    assert prior["s6"]["outcome"] == "INCONCLUSIVE_NOT_RUN" and prior["s6"]["rule_promotion"] is False
    assert prior["s7"]["memory_write"] == "NONE" and prior["s7"]["cross_brand"] is False
    brain = FakeBrain()
    st, fields, detail = ap.finalize_analytics(brain, _row(req), plan, prior)
    res = fields["result"]
    assert st == "AWAITING_APPROVAL" and res["proposal_status"] == "PENDING" and res["applied"] is False
    assert res["source_execution_ids"] == [S1, S2] and "never applied automatically" in res["payload"]
    assert brain.inserts[0]["au"] == "user:analyst" and detail["proposal_id"] == res["proposal_id"]
    after = ap.on_analytics_decision({"spec_workflow_id": "W18", "result": res}, "user:reviewer", "GO")
    assert after["approved"] and after["recorded_only"] and after["applied"] is False
    # an unapproved source stops the run at step 1; nothing is proposed
    _, (plan2, prior2, held2) = _w18_chain(reg, [_source(decision="PENDING")])
    assert held2 is not None and set(prior2) == {"s1"}
    # a measurement change -> instrument audit only, no experiment, no variants
    _, (_, prior3, held3) = _w18_chain(reg, [_source(S1, facts=[_fact("c", 150, W0, W1)], changed=True)])
    assert held3 is None and prior3["s3"]["recommendation"]["action"] == "instrument_audit"
    assert prior3["s4"]["status"] == "NOT_PLANNED" and prior3["s5"]["variants"] == []


def test_w18_regulated_property_needs_l4_and_compliance_hold(reg):
    req, (plan, prior, held) = _w18_chain(reg, [_source(facts=[_fact("c", 150, W0, W1)])], risk="REGULATED")
    assert held is None and plan.approval.level == "L4_qualified_human"
    assert prior["s3"]["threshold_level"] == "L4" and prior["s3"]["compliance_hold"] is True
    assert prior["s3"]["status"] == "HELD_FOR_COMPLIANCE"
    st, fields, _ = ap.finalize_analytics(FakeBrain(), _row(req), plan, prior)
    assert fields["result"]["approval_level"] == "L4_qualified_human" and fields["result"]["approver_role"] == "release_human"


def test_w18_from_an_approved_w17_report(reg):
    req = _req("W17", events=[ev("c1"), ev("o1", "verified_outcome", at="2026-12-02T12:00:00.000Z")])
    plan, prior, _ = _chain(reg, req)
    _, fields, _ = ap.finalize_analytics(FakeBrain(), _row(req), plan, prior)
    r = fields["result"]
    src = ap.source_fact({"execution_id": S1, "spec_workflow_id": "W17", "status": "AWAITING_APPROVAL",
                          "actor_id": "user:analyst", "result": r},
                         S1, {"decision": "GO", "approver_id": "user:reviewer", "asset_sha256": r["payload_sha256"]})
    sig = _signal([src])
    assert sig.status is ResultStatus.COMPLETED and sig.output.data_status == "SINGLE_WINDOW"
    assert all(s["segment"] for s in sig.output.signals)


def test_api_summaries_follow_the_wire_contract(reg):
    from brain_nexus.sandbox.analytics_router import analytics_summary
    from brain_nexus.tests.wire_rules import wire_errors

    reqs = [_req(observations=[obs("a"), obs("m", metric="likes", value=None)]),
            _req("W17", events=[ev("c1"), ev("o1", "verified_outcome", at="2026-12-02T12:00:00.000Z")]),
            _req("W18", source_execution_ids=[S1, S2])]
    for req in reqs:
        srcs = [_source(S1, facts=[_fact("c", 150, W0, W1)]), _source(S2, facts=[_fact("p", 200, C0, C1)])]
        plan, prior, _ = _chain(reg, req, sources=srcs if req.analytics.workflow == "W18" else None)
        st, fields, _ = ap.finalize_analytics(FakeBrain(), _row(req), plan, prior)
        view = {"execution_id": SELF, "status": st, "spec_workflow_id": plan.workflow_id, "approval_id": None,
                "objective": req.model_dump(mode="json"), "result": fields["result"], "failure": None,
                "created_at": AS_OF}
        s = analytics_summary(view)
        assert wire_errors(s) == [], (plan.workflow_id, wire_errors(s)[:5])
        assert s["report"] and s["applied"] is False and s["published"] is False
    from brain_nexus.sandbox.models import AnalyticsRunResult

    AnalyticsRunResult.model_validate(s)
