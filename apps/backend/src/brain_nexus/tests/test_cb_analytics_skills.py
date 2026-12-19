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
