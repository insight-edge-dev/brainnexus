"""Central Brain W02 (historical source ingestion and backfill) and W03 (live signal monitoring and verification),
Batch 4 lane E: every step handler and gate (as negative tests), the planner's step pins, the full chain through the
step input builder and finalize against a fake brain. Pure tests (no Postgres, no Temporal, no network, no provider).
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from brain_nexus.agents.central_brain import research_pipeline as rp
from brain_nexus.agents.central_brain import skills_research as sr
from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    IntentKind,
    ObjectiveRequest,
    ResearchParams,
    StepDisposition,
    Trust,
)
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.planner import STEP_CAPABILITY, Planner, validate_plan
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.core.contracts import Scope
from brain_nexus.prompt_registry.snapshot import pinned_snapshot

AS_OF = "2026-12-19T12:00:00.000Z"
T, B = "tenant-a", "brand-a8"
SELF = "22222222-2222-4222-8222-222222222222"
OTHER = "33333333-3333-4333-8333-333333333333"
D0, D1 = "2025-01-01T00:00:00.000Z", "2026-12-01T00:00:00.000Z"  # 23 months of demand
C0, C1 = "2026-10-01T00:00:00.000Z", "2026-12-01T00:00:00.000Z"  # 61 days of content


class FakeRT:
    def __init__(self, tools):
        self.tools, self.used = set(tools), []

    def use_tool(self, name):
        if name not in self.tools:
            raise PermissionError(name)
        self.used.append(name)

    def generate(self, prompt):
        raise AssertionError("no provider use expected in research")


@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


def src(sid="s-manual", category="search_demand", connector="manual_import", method="export",
        authorization="owner_export", ref="owner-export:2026-12", **over):
    base = {"source_id": sid, "category": category, "connector_id": connector, "method": method,
            "authorization": authorization, "authorization_ref": ref, "ai_use": "allowed"}
    base.update(over)
    return base


def syn_src(sid="s-syn", category="search_demand", **over):
    return src(sid, category, "synthetic_fixture", "api", "synthetic_fixture", None, **over)


def month(i: int) -> tuple[str, str]:
    y, m = 2025 + (i // 12), 1 + i % 12
    y2, m2 = (y, m + 1) if m < 12 else (y + 1, 1)
    return f"{y}-{m:02d}-01T00:00:00.000Z", f"{y2}-{m2:02d}-01T00:00:00.000Z"


def rec(rid, i=0, sid="s-manual", value=50.0, kind="demand", metric="search_interest", synthetic=False, **over):
    a, b = month(i) if kind == "demand" else (C0, C1)
    base = {"record_id": rid, "source_id": sid, "kind": kind, "metric": metric, "value": value,
            "unit": "index" if kind == "demand" else "count", "period_start_at": a, "period_end_at": b,
            "observed_at": "2026-12-10T00:00:00.000Z", "basis": "period_native", "evidence_ref": f"export:{rid}",
            "synthetic": synthetic, "missing_reason": None if value is not None else "not in the export"}
    base.update(over)
    return base


def _params(workflow="W02", **over):
    base: dict = {"workflow": workflow, "trigger": "missing_coverage" if workflow == "W02" else "manual_observation",
                  "sources": [src()]}
    if workflow == "W02":
        base.update(demand_window_start_at=D0, demand_window_end_at=D1)
    base.update(over)
    return ResearchParams(**base)


def _req(workflow="W02", **over):
    return ObjectiveRequest(objective=f"Research {workflow} for brand {B}", brand_id=B, platform="research",
                            channel_id="research", format=workflow.lower(), research=_params(workflow, **over))


def _ctx(req, seen=None, risk=None, history=None):
    items = [
        ContextItem(key="channel", status=ContextStatus.AVAILABLE, value={"channels": []}, source="config",
                    trust=Trust.SYSTEM),
        ContextItem(key="brand_policy", status=ContextStatus.AVAILABLE, value={"version": 0, "rules": []},
                    source="db", trust=Trust.SYSTEM),
        ContextItem(key="research_request", status=ContextStatus.AVAILABLE, value=rp.request_fact(req),
                    source="request", trust=Trust.UNTRUSTED),
        ContextItem(key="as_of", status=ContextStatus.AVAILABLE, value={"utc": AS_OF}, source="clock",
                    trust=Trust.SYSTEM),
        ContextItem(key="research_seen", status=ContextStatus.AVAILABLE, value=seen or {}, source="db",
                    trust=Trust.SYSTEM),
    ]
    if history:
        items.append(ContextItem(key="research_history", status=ContextStatus.AVAILABLE, value=history, source="db", trust=Trust.SYSTEM))
    if risk:
        items.append(ContextItem(key="property", status=ContextStatus.AVAILABLE,
                                 value={"property_id": "p", "slug": "p", "risk_class": risk}, source="db",
                                 trust=Trust.SYSTEM))
    return ExecutionContext(context_version="c" * 64, scope=Scope(tenant_id=T, brand_id=B, property_id=None),
                            actor_id="user:analyst", items=tuple(items), missing=(), policies=())


def _chain(reg, req, **ctx_over):
    ctx = _ctx(req, **ctx_over)
    plan = Planner(reg).plan(normalize(req), ctx)
    assert validate_plan(plan, reg).valid
    prior: dict = {}
    for s in plan.steps:
        assert s.disposition is StepDisposition.EXECUTE
        impl = reg.implementation(s.role_id, s.capability_id, plan.workflow_id)
        inputs = rp.step_inputs(plan, s, ctx, prior, SELF)
        rt = FakeRT(impl.tools)
        res = impl.handler(rt, impl.input_model.model_validate(inputs))
        assert set(rt.used) <= set(s.allowed_tools)
        prior[s.step_id] = impl.output_model.model_validate(res.output.model_dump(mode="json")).model_dump(mode="json")
    return plan, prior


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


# ---- contract and planning --------------------------------------------------------------------------------
def test_research_params_shape_and_honesty():
    with pytest.raises(ValidationError):  # W02 needs a demand window
        ResearchParams(workflow="W02", trigger="missing_coverage", sources=[src()])
    with pytest.raises(ValidationError):  # wrong trigger for the workflow
        _params(trigger="poll")
    with pytest.raises(ValidationError):  # missing value needs a reason; zero is not "missing"
        _params(records=[rec("r", value=None, missing_reason=None)])
    with pytest.raises(ValidationError):  # W03 carries no historical records
        _params("W03", records=[rec("r")])
    with pytest.raises(ValidationError):  # duplicate sources
        _params(sources=[src(), src()])
    with pytest.raises(ValidationError):  # research mode is exclusive to platform "research"
        ObjectiveRequest(objective="x research", brand_id=B, platform="whatsapp", channel_id="c", research=_params())


def test_planner_routes_w02_w03_with_step_pins(reg):
    plan, _ = _chain(reg, _req())
    assert plan.workflow_id == "W02" and normalize(_req()).intent.intent is IntentKind.HISTORICAL_BACKFILL
    assert [(s.role_id, s.capability_id) for s in plan.steps] == [
        ("A46", "O46"), ("A05", "C005"), ("A45", "C045"), ("A09", "C047"), ("A48", "C035"), ("A05", "C001")]
    plan3, _ = _chain(reg, _req("W03"))
    assert [(s.role_id, s.capability_id) for s in plan3.steps] == [
        ("A06", "C002"), ("A09", "C047"), ("A08", "C008"), ("A11", "C015"), ("A03", "O03")]
    for k in (("W02", 2), ("W02", 6), ("W03", 1), ("W03", 3), ("W03", 4)):
        assert k in STEP_CAPABILITY
    assert plan.spend["real_spend_cap"] == 0 and plan.approval.required


# ---- W02 ----------------------------------------------------------------------------------------------------
def test_w02_authorization_refuses_scraping_rank_checks_paid_and_unauthorized(reg):
    sources = [src("ok"), src("scr", method="scrape"), src("rank", connector="serp_rank_api", method="rank_check"),
               src("paid", paid=True), src("none", authorization="none"), src("noref", ref=None),
               src("real", connector="search_trends_api", method="api", authorization="platform_entitlement"),
               src("rev", permission_revoked=True), src("tg", category="telegram"),
               src("mis", connector="manual_import", authorization="synthetic_fixture", ref=None), syn_src()]
    _, prior = _chain(reg, _req(sources=sources))
    rows = {r["source_id"]: r for r in prior["s1"]["rows"]}
    assert rows["ok"]["status"] == "AUTHORIZED" and rows["ok"]["memory_eligible"] is True
    for answer, status, code in (("unknown", "GAP", "AI_USE_NOT_RECORDED"), ("refused", "REFUSED", "AI_USE_REFUSED")):  # TR15-01: never taken
        r = sr.authorize_source(sr.SourceIn(**src(ai_use=answer)))
        assert (r.status, r.code, r.memory_eligible) == (status, code, False)
        _, held = _chain(reg, _req(sources=[src(ai_use=answer)], records=[rec("x")]))
        assert held["s1"]["authorized"] == 0 and held["s2"]["items"] == [] and held["s4"]["records"] == [] and held["s6"]["baselines"] == []
    assert sr.SourceIn(**{k: v for k, v in src().items() if k != "ai_use"}).ai_use == "unknown"
    assert rows["scr"]["status"] == rows["rank"]["status"] == "REFUSED"
    assert rows["scr"]["code"] == rows["rank"]["code"] == "METHOD_FORBIDDEN"
    assert rows["paid"]["code"] == "PAID_CONNECTOR_NOT_ASSUMED"
    assert rows["none"]["code"] == "SOURCE_NOT_AUTHORIZED" and rows["none"]["route_to"] == "W04"
    assert rows["noref"]["code"] == "INCOMPLETE_SOURCE" and rows["noref"]["route_to"] == "W04"
    assert rows["real"]["status"] == "GAP" and rows["real"]["code"] == "PROVIDER_NOT_APPROVED"
    assert rows["rev"]["status"] == "REVOKED"
    assert rows["tg"]["status"] == "REPORTING_ONLY" and rows["tg"]["memory_eligible"] is False
    assert rows["mis"]["code"] == "AUTHORIZATION_MISMATCH"
    assert rows["s-syn"]["status"] == "AUTHORIZED" and rows["s-syn"]["memory_eligible"] is False
    assert prior["s1"]["authorized"] == 3 and "real" in prior["s1"]["route_to_w04"]
    assert sr.GATEWAY.real_adapter_constructions == 0


def test_w02_queue_groups_by_source_and_window_targets_not_hard_gate(reg):
    req = _req(sources=[src("dem"), src("hist", category="platform_history"), src("tg", category="telegram"),
                        src("bad", authorization="none")], demand_window_start_at="2026-06-01T00:00:00.000Z",
               content_window_start_at=C0, content_window_end_at=C1)
    _, prior = _chain(reg, req)
    q = prior["s2"]
    by = {(i["source_id"], i["window_kind"]): i for i in q["items"]}
    assert set(by) == {("dem", "demand"), ("hist", "content"), ("tg", "content")}
    assert by[("dem", "demand")]["target_status"] == "BELOW_TARGET"  # 6 months < 12: noted, never blocking
    assert by[("hist", "content")]["target_status"] == "MEETS_TARGET"
    assert q["hard_gate"] is False and any("not a hard gate" in n for n in q["notes"])
    assert {s["source_id"] for s in q["skipped"]} == {"bad"}
    # without a content window, content sources are skipped (not invented)
    _, p2 = _chain(reg, _req(sources=[src("hist", category="platform_history")]))
    assert p2["s2"]["items"] == [] and "no content window" in p2["s2"]["skipped"][0]["reason"]


def test_w02_manifests_bounded_retries_never_zero_and_no_secrets(reg):
    sources = [syn_src("ok"), syn_src("tr", simulate="transient"), syn_src("fl", simulate="failed"),
               syn_src("rl", simulate="rate_limited"), syn_src("dl", simulate="delayed"),
               syn_src("un", simulate="unavailable"), src("man")]
    records = [rec("a", sid="ok", synthetic=True), rec("b", sid="tr", synthetic=True),
               rec("c", sid="fl", synthetic=True), rec("m1", sid="man"),
               rec("leak", 1, sid="man", evidence_ref="export api_key=abc123SECRETxyz")]
    _, prior = _chain(reg, _req(sources=sources, records=records))
    man = {m["source_id"]: m for m in prior["s3"]["manifests"]}
    assert man["ok"]["outcome"] == "FETCHED" and man["ok"]["attempts"] == 1 and man["ok"]["record_count"] == 1
    assert man["tr"]["outcome"] == "FETCHED" and man["tr"]["attempts"] == 2
    assert man["fl"]["outcome"] == "FAILED" and man["fl"]["attempts"] == 3 and man["fl"]["record_count"] is None
    assert man["rl"]["outcome"] == "RATE_LIMITED" and man["rl"]["backoff_s"] == [2, 4]
    for k in ("fl", "rl", "dl", "un"):
        assert man[k]["record_count"] is None and man[k]["records"] == []  # never zero
    assert man["dl"]["outcome"] == "DELAYED" and man["un"]["outcome"] == "UNAVAILABLE"
    assert prior["s3"]["secrets_withheld"] == 1 and man["man"]["record_count"] == 1
    assert "abc123SECRETxyz" not in str(prior)  # the secret-like value never appears in any output
    cov = {c["source_id"]: c for c in prior["s4"]["coverage"]}
    assert cov["fl"]["periods_usable"] is None and cov["fl"]["route_to"] == "W04"
    assert cov["un"]["status"] == "UNAVAILABLE" and cov["dl"]["status"] == "DELAYED"


def test_w02_validation_rejects_current_counters_replays_and_flags_conflicts(reg):
    records = [rec("a", 0), rec("b", 1, basis="current_counter"), rec("c", 2), rec("c", 2),
               rec("d", 3, value=10.0), rec("e", 3, value=20.0), rec("f", 4, value=None),
               rec("old", 5), rec("out", 0, period_start_at="2024-01-01T00:00:00.000Z",
                                  period_end_at="2024-02-01T00:00:00.000Z")]
    _, prior = _chain(reg, _req(records=records), seen={OTHER: ["old"], SELF: ["a"]})
    v = {}
    for x in prior["s4"]["records"]:
        v.setdefault(x["record_id"], []).append(x)
    assert v["a"][0]["status"] == "VALID"  # the run's own id is not a replay of itself
    assert v["b"][0]["status"] == "REJECTED" and "today's post counter" in v["b"][0]["reasons"][0]
    assert v["c"][0]["status"] == "VALID" and v["c"][1]["status"] == "REJECTED"  # in-run replay
    assert v["d"][0]["status"] == v["e"][0]["status"] == "CONFLICT"  # never averaged
    assert v["f"][0]["status"] == "MISSING" and v["f"][0]["value"] is None  # never 0
    assert v["old"][0]["status"] == "REJECTED"  # replay from an earlier run
    assert v["out"][0]["status"] == "REJECTED" and "outside the queued window" in v["out"][0]["reasons"][0]
    assert prior["s4"]["conflicts"] == 2 and prior["s4"]["missing"] == 1


def test_w02_evidence_isolates_telegram_and_synthetic(reg):
    req = _req(sources=[src("m"), src("tg", category="telegram"), syn_src("sy"), src("rv", permission_revoked=True)],
               content_window_start_at=C0, content_window_end_at=C1,
               records=[rec("m1", sid="m"), rec("t1", sid="tg", kind="content", metric="views"),
                        rec("s1", sid="sy", synthetic=True), rec("x", sid="m", basis="current_counter")])
    _, prior = _chain(reg, req)
    e = prior["s5"]
    assert e["searchable_after_approval"] == ["m1"] and e["reporting_only"] == ["t1"]
    assert e["synthetic_labelled"] == ["s1"] and e["memory_write"] == "NONE" and e["cross_brand"] is False
    assert e["search_status"] == "PENDING_HUMAN_APPROVAL"
    refs = {x["ref"] for x in e["exclusions"]}
    assert {"record:x", "source:rv"} <= refs


def test_w02_chain_and_finalize(reg):
    req = _req(records=[rec(f"r{i}", i, value=40.0 + i) for i in range(6)])
    plan, prior = _chain(reg, req)
    brief = prior["s6"]
    assert brief["evidence_status"] == "RECORDED" and brief["day1_hold"] is False
    b = brief["baselines"][0]
    assert b["status"] == "BASELINE" and b["periods"] == 6 and b["median"] == 42.5
    brain = FakeBrain()
    st, fields, _ = rp.finalize_research(brain, _row(req), plan, prior)
    res = fields["result"]
    assert st == "AWAITING_APPROVAL" and res["published"] is False and res["synthetic"] is True
    assert brain.inserts[0]["au"] == "user:analyst" and brain.inserts[0]["h"] == res["payload_sha256"]
    tampered = {**prior, "s4": {**prior["s4"], "usable": 99}}
    st2, f2, _ = rp.finalize_research(FakeBrain(), _row(req), plan, tampered)
    assert st2 == "HELD" and "hash chain" in f2["failure"]["message"]
    # every source stopped -> HELD and routed to W04 (connector stopped, gap marked)
    req3 = _req(sources=[src("n", authorization="none"), src("p", paid=True)])
    plan3, prior3 = _chain(reg, req3)
    brain3 = FakeBrain()
    st3, f3, _ = rp.finalize_research(brain3, _row(req3), plan3, prior3)
    assert st3 == "HELD" and f3["failure"]["code"] == "SOURCE_NOT_AUTHORIZED" and f3["failure"]["route_to"] == "W04"
    assert brain3.inserts == []


def test_w02_ninety_days_of_two_years_name_what_is_missing_and_a_replay_loses_nothing(reg):
    """T004, TR15-02: the source holds 90 days of 24 asked months. What is missing is named with its dates, Day 1 goes on, and the same
    delivery again counts nothing twice and does not turn into a gap."""
    asked = {"demand_window_start_at": "2024-12-01T00:00:00.000Z", "demand_window_end_at": D1}
    weeks = [(f"2026-{m:02d}-{d:02d}", f"2026-{m2:02d}-{d2:02d}") for (m, d), (m2, d2) in (((9, 2), (10, 2)), ((10, 2), (11, 1)), ((11, 1), (12, 1)))]
    records = [rec(f"w{i}", period_start_at=f"{a}T00:00:00.000Z", period_end_at=f"{b}T00:00:00.000Z") for i, (a, b) in enumerate(weeks)]
    # a second figure for the same time is no second time
    records.append(rec("half", metric="bookings", period_start_at="2026-10-10T00:00:00.000Z", period_end_at="2026-10-20T00:00:00.000Z"))
    req = _req(records=records, **asked)
    plan, prior = _chain(reg, req)
    c = prior["s4"]["coverage"][0]
    assert (c["status"], c["periods_usable"], c["months_covered"], c["days_covered"], c["days_asked"]) == ("PARTIAL", 4, 2.96, 90, 730)
    assert c["missing"] == [{"start_at": "2024-12-01T00:00:00.000Z", "end_at": "2026-09-02T00:00:00.000Z"}]
    st, fields, _ = rp.finalize_research(FakeBrain(), _row(req), plan, prior)
    assert st == "AWAITING_APPROVAL" and fields["result"]["day1_hold"] is False  # a source without history never holds Day 1
    assert fields["result"]["coverage_gaps"] == ["s-manual/demand: PARTIAL, 90 of 730 days; missing: 2024-12-01 until before 2026-09-02"]

    again, seen = _req(records=records, **asked), {OTHER: [r["record_id"] for r in records]}
    _, waiting = _chain(reg, again, seen=seen)  # nobody approved the first delivery yet: its figures do not count
    assert waiting["s4"]["usable"] == 0 and waiting["s4"]["rejected"] == 4 and waiting["s4"]["coverage"][0]["status"] == "GAP"
    held = [{**x, "run_id": OTHER} for x in prior["s4"]["records"]]
    _, replay = _chain(reg, again, seen=seen, history=held)
    r = replay["s4"]["coverage"][0]
    assert replay["s4"]["usable"] == 0 and all("already ingested" in x["reasons"][0] for x in replay["s4"]["records"])
    assert (r["status"], r["periods_usable"], r["periods_known"], r["days_covered"], r["route_to"]) == ("PARTIAL", 0, 4, 90, None)
    assert r["missing"] == c["missing"]
    assert {b["metric"]: b["periods"] for b in replay["s6"]["baselines"]} == {b["metric"]: b["periods"] for b in prior["s6"]["baselines"]}


def test_w02_a_hole_in_the_middle_is_missing_too_and_the_newest_time_comes_first(reg):
    far = {"demand_window_start_at": D0, "demand_window_end_at": D1}
    _, prior = _chain(reg, _req(records=[rec(f"r{i}", i) for i in range(23) if i != 9], **far))
    c = prior["s4"]["coverage"][0]  # above the wished-for length, and still not all that was asked for
    assert c["status"] == "PARTIAL" and c["missing"] == [{"start_at": "2025-10-01T00:00:00.000Z", "end_at": "2025-11-01T00:00:00.000Z"}]
    _, full = _chain(reg, _req(records=[rec(f"r{i}", i) for i in range(23)], **far))
    assert full["s4"]["coverage"][0]["status"] == "COVERED" and full["s4"]["coverage"][0]["missing"] == [] and full["s6"]["coverage_gaps"] == []
    _, two = _chain(reg, _req(sources=[src("dem"), src("own", category="platform_history")], content_window_start_at=C0, content_window_end_at=C1, **far))
    assert [i["source_id"] for i in two["s2"]["items"]] == ["own", "dem"]


def test_w02_day1_not_held_for_missing_backfill(reg):
    req = _req(sources=[src("m"), syn_src("dl", simulate="delayed")], records=[rec("only", 0, sid="m")])
    plan, prior = _chain(reg, req)
    brief = prior["s6"]
    assert brief["baselines"][0]["status"] == "INSUFFICIENT_HISTORY" and brief["baselines"][0]["median"] is None
    assert brief["day1_hold"] is False and any("Day 1 is not held" in s for s in brief["statements"])
    st, fields, _ = rp.finalize_research(FakeBrain(), _row(req), plan, prior)
    assert st == "AWAITING_APPROVAL" and fields["result"]["day1_hold"] is False  # missing backfill never holds Day 1
    assert any("DELAYED" in g for g in fields["result"]["coverage_gaps"])


# ---- W03 ----------------------------------------------------------------------------------------------------
def sig(sid, source="s-manual", evidence=(), expires="2026-12-25T00:00:00.000Z", synthetic=False, **over):
    base = {"signal_id": sid, "source_id": source, "kind": "search_spike", "topic": f"topic {sid}",
            "claim": f"interest in {sid} rose this week", "observed_at": "2026-12-18T00:00:00.000Z",
            "expires_at": expires, "evidence": list(evidence), "risk": "low", "urgency": "medium",
            "synthetic": synthetic}
    base.update(over)
    return base


def ev(ref, source, stance="supports"):
    return {"evidence_ref": f"ev:{ref}", "source_id": source, "stance": stance, "synthetic": False}


def aud(aid, signal, **over):
    base = {"audience_id": aid, "signal_id": signal, "segment": "learners 25-34", "aggregate": True,
            "consented": True, "cohort_size": 400, "attributes": ["age_band"], "evidence_ref": f"agg:{aid}",
            "synthetic": False}
    base.update(over)
    return base


TWO = [src("s-manual"), src("s-news", category="news")]


def test_w03_candidates_entitlement_dedup_expiry_and_w04_route(reg):
    sources = [*TWO, src("real", connector="news_feed_api", method="api", authorization="platform_entitlement",
                         poll_interval_minutes=30),
               syn_src("un", simulate="unavailable"), src("tg", category="telegram"), syn_src("sy", poll_interval_minutes=60)]
    signals = [sig("ok"), sig("dup"), sig("dup"), sig("old", expires="2026-12-19T00:00:00.000Z"),
               sig("rl", source="real"), sig("u", source="un", synthetic=True), sig("t", source="tg"),
               sig("ghost", source="nowhere"), sig("seen")]
    _, prior = _chain(reg, _req("W03", sources=sources, signals=signals), seen={OTHER: ["seen"]})
    c = prior["s1"]
    by = {}
    for x in c["candidates"]:
        by.setdefault(x["signal_id"], []).append(x["status"])
    assert by["ok"] == ["CANDIDATE"] and by["dup"] == ["CANDIDATE", "DUPLICATE"] and by["seen"] == ["DUPLICATE"]
    assert by["old"] == ["EXPIRED"] and by["rl"] == ["REJECTED"] and by["ghost"] == ["REJECTED"]
    assert by["u"] == ["NOT_FETCHED"] and by["t"] == ["REJECTED"]  # Telegram is never a trend trigger
    assert {"real", "un"} <= set(c["route_to_w04"])
    assert [t["source_id"] for t in c["polling_targets"]] == ["sy"]  # only entitled polling targets


def test_w03_two_places_of_one_publisher_confirm_nothing(reg):
    """Two pages of one website, or one proof entered for both places, are one voice; another website is a second one."""
    def told(one, two):
        said = [{**ev("x", "s-manual"), "evidence_ref": one}, {**ev("x", "s-news"), "evidence_ref": two}]
        _, prior = _chain(reg, _req("W03", sources=TWO, signals=[sig("a", evidence=said)]))
        d = prior["s2"]["dossiers"][0]
        return d["status"], d["voices"], len(d["supporting_sources"])

    assert told("https://news.example.org/1", "https://www.example.org/2") == ("PENDING_EVIDENCE", 1, 2)
    assert told("ev:agency", "ev:agency") == ("PENDING_EVIDENCE", 1, 2)
    assert told("https://news.example.org/1", "https://daily.example.net/1") == ("VERIFIED", 2, 2)


def test_w03_one_announcement_through_two_places_is_one_subject(reg):
    """T010: the same announcement with the same first source reaches two connectors; the monitor runs twice."""
    words = {"topic": "Rye week", "claim": "The bakers' guild holds its rye week in May"}
    first = sig("a1", source="s-manual", evidence=[ev("guild-notice", "s-news")], **words)
    twin = sig("b7", source="s-news", evidence=[ev("guild-notice", "s-news")], risk="medium", **{**words, "claim": words["claim"].upper() + "."})
    other = sig("c3", source="s-news", evidence=[ev("guild-notice", "s-news")], topic="Rye week", claim="The guild elects a new chair")
    _, prior = _chain(reg, _req("W03", sources=TWO, signals=[first, twin, other], audience=[aud("ok", "b7")]))
    by = {c["signal_id"]: c for c in prior["s1"]["candidates"]}
    assert by["a1"]["status"] == "CANDIDATE" and by["b7"]["status"] == "DUPLICATE" and by["b7"]["same_as"] == "a1"
    assert by["c3"]["status"] == "CANDIDATE"  # another statement of the same source is another subject
    dossiers = {d["signal_id"]: d for d in prior["s2"]["dossiers"]}
    assert set(dossiers) == {"a1", "c3"}
    opps = [o for o in prior["s4"]["opportunities"] if o["topic"] == "Rye week" and o["signal_id"] == "a1"]
    assert len(opps) == 1 and [r["source_id"] for r in opps[0]["source_refs"]] == ["s-manual", "s-news"]
    assert opps[0]["risk"] == "medium" and any("counted once" in r for r in opps[0]["rationale"])
    assert prior["s3"]["by_signal"] == {"a1": ["learners 25-34"]}  # what was said about the second note belongs to the one subject
    assert len([q for q in prior["s5"]["items"] if q["opportunity_id"] == opps[0]["opportunity_id"]]) == 1
    # the second run, with the same announcement under a third number: no second piece of work
    seen = rp.seen_from_rows([{"execution_id": OTHER, "status": sorted(rp.LIVE_STATUSES)[0], "objective": {"research": {"workflow": "W03", "signals": [first, twin]}}}], "W03")
    _, later = _chain(reg, _req("W03", sources=TWO, signals=[{**twin, "signal_id": "d9"}]), seen=seen)
    assert [c["status"] for c in later["s1"]["candidates"]] == ["DUPLICATE"] and later["s4"]["opportunities"] == []


def test_w03_only_a_refused_or_withdrawn_entry_can_be_entered_again():
    said = {"topic": "Rye week", "claim": "The guild holds its rye week in May", "evidence": [ev("guild-notice", "s-news")]}
    def seen(decision, workflow="W03", **research):
        return rp.seen_from_rows([{"execution_id": OTHER, "status": "AWAITING_APPROVAL", "approval_decision": decision,
                                   "objective": {"research": {"workflow": workflow, **research}}}], workflow)
    signals = [sig("a1", source="s-manual", **said)]
    for decision in ("PENDING", "GO", None):
        assert "a1" in seen(decision, signals=signals)[OTHER], decision
    for decision in ("REJECTED", "REVOKED"):
        assert seen(decision, signals=signals) == {}, decision
        assert seen(decision, "W02", records=[{"record_id": "r1"}]) == {}, decision


def test_w03_the_message_says_what_became_of_the_first_entry():
    at = datetime(2026, 12, 3, 9, tzinfo=timezone.utc)
    row = {"execution_id": OTHER, "status": "AWAITING_APPROVAL", "created_at": at, "result": {"title": "Observed demand (2)"}}
    def says(**over):
        return sr.entered_before("Rye week", rp.entered_from_rows([{**row, **over}])[OTHER])
    waits = says(approval_decision="PENDING")
    assert "waits for the decision" in waits and 'under Approvals as "Observed demand (2)", since 3 December 2026, 09:00 UTC' in waits
    assert "is approved already" in says(approval_decision="GO")
    assert "being checked right now" in says(approval_decision=None, status="RUNNING", result=None)
    assert sr.entered_before("Rye week", None) == '"Rye week" was entered before.'  # nothing is said that is not known


def test_w03_a_place_that_repeats_the_same_source_confirms_nothing(reg):
    """Two connectors that pass on one notice are one source: without an independent one it stays unconfirmed."""
    sources = [*TWO, src("s-third", category="news")]
    said = {"topic": "Rye week", "claim": "The guild holds its rye week in May"}
    signals = [sig("a1", source="s-manual", evidence=[ev("guild-notice", "s-manual")], **said), sig("b7", source="s-third", evidence=[ev("guild-notice", "s-manual")], **said)]
    _, prior = _chain(reg, _req("W03", sources=sources, signals=signals))
    (d,) = prior["s2"]["dossiers"]
    assert d["status"] == "PENDING_EVIDENCE" and d["supporting_sources"] == ["s-manual"] and len(d["source_refs"]) == 2


def test_w03_verification_never_unverified_as_fact_and_conflicts_hold(reg):
    signals = [sig("v", evidence=[ev("n1", "s-news")]), sig("p"),
               sig("c", evidence=[ev("n2", "s-news"), ev("n3", "s-news", "contradicts")]),
               sig("x", evidence=[ev("bad", "unknown-src")])]
    _, prior = _chain(reg, _req("W03", sources=TWO, signals=signals))
    d = {x["signal_id"]: x for x in prior["s2"]["dossiers"]}
    assert d["v"]["status"] == "VERIFIED" and d["v"]["claim_status"] == "VERIFIED"
    assert d["p"]["status"] == "PENDING_EVIDENCE" and d["p"]["claim_status"] == "UNVERIFIED"
    assert d["c"]["status"] == "CONFLICTING" and "clarification" in d["c"]["next_action"]
    assert d["x"]["status"] == "PENDING_EVIDENCE"  # evidence from an unauthorized source does not count
    assert d["v"]["confidence"] > d["p"]["confidence"] > d["c"]["confidence"]
    opp = {o["signal_id"] for o in prior["s4"]["opportunities"]}
    assert opp == {"v"}  # an unverified or contested claim is never an opportunity


def test_w03_audience_only_aggregate_consented_no_sensitive_profiling(reg):
    signals = [sig("v", evidence=[ev("n1", "s-news")])]
    audience = [aud("ok", "v"), aud("ind", "v", aggregate=False), aud("nc", "v", consented=False),
                aud("small", "v", cohort_size=12), aud("sens", "v", attributes=["religion", "age_band"]),
                aud("nosig", "zzz")]
    _, prior = _chain(reg, _req("W03", sources=TWO, signals=signals, audience=audience))
    a = prior["s3"]
    assert [x["audience_id"] for x in a["accepted"]] == ["ok"] and a["individual_profiles"] == 0
    rej = {x["audience_id"]: " ".join(x["reasons"]) for x in a["rejected"]}
    assert "aggregate" in rej["ind"] and "consent" in rej["nc"] and "below" in rej["small"]
    assert "sensitive" in rej["sens"] and "dossier" in rej["nosig"]


def test_w03_opportunities_no_auto_publish_no_ranking_claim_with_expiry(reg):
    signals = [sig("v", evidence=[ev("n1", "s-news")]),
               sig("rank", evidence=[ev("n2", "s-news")], claim="our channel ranks first for this query")]
    _, prior = _chain(reg, _req("W03", sources=TWO, signals=signals, audience=[aud("ok", "v")]))
    o = prior["s4"]
    assert [x["signal_id"] for x in o["opportunities"]] == ["v"]
    opp = o["opportunities"][0]
    assert opp["auto_publish"] is False and opp["ranking_claim"] is None and opp["expires_at"] == sig("v")["expires_at"]
    assert any("audience context" in r for r in opp["rationale"])
    assert "ranking claim" in o["not_scored"][0]["reason"]


def test_w03_queue_risk_overrides_urgency(reg):
    signals = [sig("hi", evidence=[ev("n1", "s-news")], risk="high", urgency="high"),
               sig("lo", evidence=[ev("n2", "s-news")], risk="low", urgency="high")]
    _, prior = _chain(reg, _req("W03", sources=TWO, signals=signals))
    q = {i["opportunity_id"]: i for i in prior["s5"]["items"]}
    opp = {o["signal_id"]: o["opportunity_id"] for o in prior["s4"]["opportunities"]}
    hi, lo = q[opp["hi"]], q[opp["lo"]]
    assert hi["priority"] == "RISK_REVIEW_FIRST" and hi["urgency_overridden_by_risk"] is True
    assert hi["sla_hours"] == 168 and hi["approval_level"] == "L4_qualified_human"  # never fast-tracked
    assert lo["priority"] == "HIGH" and lo["sla_hours"] == 24 and lo["approval_level"] == "sandbox_review"
    assert prior["s5"]["items"][0]["opportunity_id"] == opp["hi"]  # risk review first
    assert all(i["dispatch"] == "NOT_DISPATCHED" and i["requires_human_approval"] for i in prior["s5"]["items"])
    assert prior["s5"]["published"] is False
    assert hi["sla_due_at"] <= hi["expires_at"]
    _, reg_prior = _chain(reg, _req("W03", sources=TWO, signals=signals[1:]), risk="REGULATED")
    assert reg_prior["s5"]["items"][0]["priority"] == "RISK_REVIEW_FIRST"  # regulated property: always reviewed


def test_w03_chain_and_finalize(reg):
    req = _req("W03", sources=TWO, signals=[sig("v", evidence=[ev("n1", "s-news")]), sig("p")])
    plan, prior = _chain(reg, req)
    brain = FakeBrain()
    st, fields, detail = rp.finalize_research(brain, _row(req), plan, prior)
    res = fields["result"]
    assert st == "AWAITING_APPROVAL" and detail["queued"] == 1 and res["published"] is False
    assert brain.inserts and brain.inserts[0]["h"] == res["payload_sha256"]
    # conflicting evidence only -> HELD for clarification, nothing to approve
    req2 = _req("W03", sources=TWO, signals=[sig("c", evidence=[ev("n", "s-news", "contradicts")])])
    plan2, prior2 = _chain(reg, req2)
    b2 = FakeBrain()
    st2, f2, _ = rp.finalize_research(b2, _row(req2), plan2, prior2)
    assert st2 == "HELD" and f2["failure"]["code"] == "CONFLICTING_EVIDENCE" and b2.inserts == []
    # pending evidence only -> HELD, routed to W04
    req3 = _req("W03", sources=TWO, signals=[sig("p")])
    plan3, prior3 = _chain(reg, req3)
    st3, f3, _ = rp.finalize_research(FakeBrain(), _row(req3), plan3, prior3)
    assert st3 == "HELD" and f3["failure"]["code"] == "PENDING_EVIDENCE" and f3["failure"]["route_to"] == "W04"
    tampered = {**prior, "s2": {**prior["s2"], "verified": 7}}
    st4, f4, _ = rp.finalize_research(FakeBrain(), _row(req), plan, tampered)
    assert st4 == "HELD" and "hash chain" in f4["failure"]["message"]


def test_research_decision_is_recorded_only():
    out = rp.on_research_decision({"spec_workflow_id": "W03"}, "approver-1", "GO")
    assert out["approved"] and out["published"] is False and out["dispatched"] is False and out["applied"] is False
