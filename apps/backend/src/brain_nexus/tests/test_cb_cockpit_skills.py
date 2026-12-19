"""Central Brain W19 (Decision cockpit and scoped reporting): allowed query scope, scoped measures, decision cards,
verified activity stream and the approved reporting view, then planning, the full chain through the input builder
and finalize against a fake brain, the read-only snapshot (collection stubbed) and the API models. Pure tests (no
DB, no network).

W19 gates (spec): founder internal, team authorized assigned work, clients only permitted brand views, no
browser-only security; no artificial universal ranking or missing values disguised as zero; require versioned
approval, hold or escalation; disconnected or sample stream clearly labelled, never fabricate live nodes; client
sees approved subset, no confidential rationale across brands.
"""

from __future__ import annotations

import copy
import json
from contextlib import contextmanager

import pytest

from brain_nexus.agents.central_brain import cockpit_pipeline as cp
from brain_nexus.agents.central_brain import skills_cockpit as sc
from brain_nexus.agents.central_brain.contracts import (
    CockpitParams,
    ContextItem,
    ContextStatus,
    ExecutionContext,
    ObjectiveRequest,
    ResultStatus,
    StepDisposition,
    Trust,
)
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.planner import Planner, validate_plan
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.prompt_registry.snapshot import pinned_snapshot

B, OTHER = "b", "b-other"
AS_OF = "2026-12-19T12:00:00.000Z"


@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


class FakeRT:
    def __init__(self, tools):
        self.tools, self.used = set(tools), []

    def use_tool(self, name):
        if name not in self.tools:
            raise PermissionError(name)
        self.used.append(name)

    def generate(self, prompt):
        raise AssertionError("no provider use expected")


def _impl(role):
    return next(i for i in sc.COCKPIT_IMPLEMENTATIONS if i.role_id == role)


def _run(role, **inputs):
    impl = _impl(role)
    return impl.handler(FakeRT(impl.tools), impl.input_model.model_validate(inputs))


def _src(name, rows, last, readable=True):
    return {"source": cp.SOURCE_NAMES[name], "readable": readable, "rows": rows, "last_seen_at": last,
            "error": None if readable else "OperationalError"}


def _collected(brand=B, w04=True, events_last="2026-12-19T11:00:00.000Z", events_readable=True):
    ex = [
        {"execution_id": "e-ok", "brand_id": brand, "workflow_id": "W12", "status": "AWAITING_APPROVAL",
         "failure_class": None, "failure_code": None, "failure_message": "", "approval_id": "ap-1",
         "updated_at": "2026-12-19T10:00:00.000Z", "synthetic": True},
        {"execution_id": "e-fail", "brand_id": brand, "workflow_id": "W09", "status": "FAILED",
         "failure_class": "TIMEOUT", "failure_code": None, "failure_message": "step s3 timed out",
         "approval_id": None, "updated_at": "2026-12-18T10:00:00.000Z", "synthetic": True},
        {"execution_id": "e-thin", "brand_id": brand, "workflow_id": "W12", "status": "HELD",
         "failure_class": "OUTPUT_INVALID", "failure_code": None,
         "failure_message": "no approved brand knowledge for this topic; content would require fabricated facts",
         "approval_id": None, "updated_at": "2026-12-17T10:00:00.000Z", "synthetic": True},
    ]
    if w04:
        ex.append({"execution_id": "e-w04", "brand_id": brand, "workflow_id": "W04", "status": "AWAITING_APPROVAL",
                   "failure_class": None, "failure_code": None, "failure_message": "", "approval_id": "ap-ev",
                   "updated_at": "2026-12-16T10:00:00.000Z", "synthetic": True})
    gaps = [{"execution_id": "e-w04", "brand_id": brand, "channel_id": "ch-yt", "platform": "youtube",
             "metric": "views", "status": "MISSING", "window": "2026-12-01..2026-12-07", "approval_id": "ap-ev",
             "updated_at": "2026-12-16T10:00:00.000Z"}] if w04 else []
    return {
        "executions": ex,
        "approvals": [{"approval_id": "ap-1", "brand_id": brand, "subject": "brain:e-ok:Stop-loss basics",
                       "decision": "PENDING", "level": "sandbox_review", "risk_class": "standard",
                       "created_at": "2026-12-19T10:00:00.000Z", "synthetic": True},
                      {"approval_id": "ap-2", "brand_id": brand, "subject": "brain:e-x:Older approved",
                       "decision": "GO", "level": "sandbox_review", "risk_class": "standard",
                       "created_at": "2026-12-15T10:00:00.000Z", "synthetic": True}],
        "holds": [{"impact_id": "17", "brand_id": brand, "policy_id": "pol-1", "policy_version": 3,
                   "subject_kind": "calendar_entry", "subject_id": "ce-9", "action": "HELD",
                   "reasons": ["prohibited phrase 'guaranteed'"], "created_at": "2026-12-18T09:00:00.000Z"}],
        "calendar": [{"entry_id": "ce-1", "brand_id": brand, "channel_id": "ch-wa", "platform": "whatsapp",
                      "planned_date": "2026-12-21", "topic": "position size", "priority": 2, "status": "PLANNED",
                      "approval_id": None, "last_error": None, "version": 2,
                      "updated_at": "2026-12-18T08:00:00.000Z", "synthetic": True},
                     {"entry_id": "ce-old", "brand_id": brand, "channel_id": "ch-wa", "platform": "whatsapp",
                      "planned_date": "2026-12-01", "topic": "old entry", "priority": 1, "status": "PLANNED",
                      "approval_id": None, "last_error": None, "version": 1,
                      "updated_at": "2026-11-30T08:00:00.000Z", "synthetic": True}],
        "gaps": gaps,
        "events": [{"execution_id": "e-ok", "brand_id": brand, "workflow_id": "W12", "seq": 9, "kind": "transition",
                    "to_status": "AWAITING_APPROVAL", "step_id": None, "role_id": None, "capability_id": None,
                    "created_at": events_last}] if events_last else [],
        "sources": {"executions": _src("executions", len(ex), "2026-12-19T10:00:00.000Z"),
                    "approvals": _src("approvals", 2, "2026-12-19T10:00:00.000Z"),
                    "policy_holds": _src("policy_holds", 1, "2026-12-18T09:00:00.000Z"),
                    "calendar": _src("calendar", 2, "2026-12-18T08:00:00.000Z"),
                    "manual_evidence": _src("manual_evidence", len(gaps), "2026-12-16T10:00:00.000Z" if w04 else None),
                    "events": _src("events", 1 if events_last else 0, events_last, events_readable),
                    "audit": _src("audit", 0, "2026-12-19T11:00:00.000Z")},
        "as_of": AS_OF, "today": "2026-12-19", "window_days": 7,
    }


def _scope(audience="team", brand=B, observed=(B,), tenant_wide=False):
    return sc.query_scope_view(audience, ("publisher",), tenant_wide, brand, observed)


def _measures(c, scope=None):
    return sc.measure_view(scope or _scope(), c["window_days"], c["as_of"], c["executions"], c["approvals"],
                           c["holds"], c["calendar"], c["gaps"], c["sources"])


def _by_id(meas):
    return {m["measure_id"]: m for m in meas["measures"]}


# ---- step 1: A46 O46 -------------------------------------------------------------------------------------
def test_scope_audience_from_roles_and_deny_by_default():
    assert sc.audience_for({"publisher", "sandbox_approver"}) == "team"
    assert sc.audience_for({"founder"}) == "founder"
    assert sc.audience_for({"founder", "client_viewer"}) == "client"  # most restrictive role wins
    assert sc.audience_for(set()) is None and sc.audience_for({"requester"}) is None
    res = _run("A46", audience="team", requester_roles=("publisher",), tenant_wide=False, brand_id=B,
               observed_brands=(B,))
    assert res.status is ResultStatus.COMPLETED and res.output.decision == "ALLOW"
    assert set(res.output.allowed_sections) == set(sc.INTERNAL_SECTIONS)
    assert res.output.browser_only_security is False and "server" in res.output.enforced_by
    none = _run("A46", audience=None, requester_roles=(), tenant_wide=False, brand_id=B, observed_brands=())
    assert none.status is ResultStatus.HELD and none.output.decision == "DENY" and none.output.allowed_sections == ()
    unassigned = sc.query_scope_view("team", ("publisher",), True, B, ())
    assert unassigned["decision"] == "DENY"  # a tenant-wide team principal is not assigned brand work
    assert sc.query_scope_view("founder", ("founder",), True, B, ())["decision"] == "ALLOW"
    client = sc.query_scope_view("client", ("client_viewer",), False, B, ())
    assert client["allowed_sections"] == ["approved_reporting_view"] and "measures" in client["denied_sections"]


def test_scope_refuses_foreign_brand_rows():
    res = _run("A46", audience="founder", requester_roles=("founder",), tenant_wide=True, brand_id=B,
               observed_brands=(B, OTHER))
    assert res.status is ResultStatus.HELD and res.output.decision == "DENY" and res.output.foreign_brand_rows == 1


def test_client_cannot_run_internal_reporting():
    res = _run("A46", audience="client", requester_roles=("client_viewer",), tenant_wide=False, brand_id=B,
               observed_brands=(B,))
    assert res.status is ResultStatus.HELD and "client" in res.warnings[0]


# ---- step 2: A38 C048 ------------------------------------------------------------------------------------
def test_measures_count_real_rows_and_missing_is_not_zero():
    c = _collected()
    res = _run("A38", scope=_scope(), window_days=7, as_of=AS_OF, executions=c["executions"],
               approvals=c["approvals"], holds=c["holds"], calendar=c["calendar"], gaps=c["gaps"],
               sources=c["sources"])
    assert res.status is ResultStatus.COMPLETED
    m = {x["measure_id"]: x for x in res.output.measures}
    assert m["executions_by_workflow_status"]["value"] == 4
    assert {"workflow_id": "W09", "status": "FAILED", "count": 1} in m["executions_by_workflow_status"]["breakdown"]
    assert m["pending_approvals"]["value"] == 1 and m["approved_items"]["value"] == 1
    assert m["policy_holds"]["value"] == 1 and m["failed_executions"]["value"] == 1
    assert m["failed_executions"]["breakdown"] == [{"failure_class": "TIMEOUT", "count": 1}]
    assert m["thin_knowledge_holds"]["value"] == 1 and m["evidence_gaps"]["value"] == 1
    # provider analytics are MISSING with a reason, never zero; no ranking anywhere
    for k in ("platform_reach", "platform_engagement"):
        assert m[k]["value"] is None and m[k]["status"] == "MISSING" and "C103" in m[k]["missing_reason"]
    assert res.output.ranking is None and res.output.universal_ranking is False
    # no W04 run at all: coverage is unknown -> MISSING, not 0
    no04 = _by_id(_measures(_collected(w04=False)))
    assert no04["evidence_gaps"]["value"] is None and "not zero" in no04["evidence_gaps"]["missing_reason"]
    # an unreadable source makes its measures MISSING, never 0
    c2 = _collected()
    c2["sources"]["approvals"] = _src("approvals", 0, None, readable=False)
    m2 = _by_id(_measures(c2))
    assert m2["pending_approvals"]["value"] is None and m2["pending_approvals"]["status"] == "MISSING"
    assert "not readable" in m2["pending_approvals"]["missing_reason"]
    # zero recorded rows in a readable source is a measured 0 (a count of rows), not a fabricated value
    c3 = _collected()
    c3["holds"] = []
    assert _by_id(_measures(c3))["policy_holds"]["value"] == 0


def test_measures_drop_cross_brand_rows():
    c = _collected()
    foreign = _collected(brand=OTHER)
    mixed = {k: (c[k] + foreign[k]) if isinstance(c[k], list) else c[k] for k in c}
    meas = _measures(mixed)
    assert meas["excluded_foreign_rows"] == sum(len(foreign[k]) for k in ("executions", "approvals", "holds",
                                                                          "calendar", "gaps"))
    assert _by_id(meas)["executions_by_workflow_status"]["value"] == 4  # only this brand's rows
    res = _run("A38", scope=_scope(), window_days=7, as_of=AS_OF, executions=mixed["executions"],
               approvals=mixed["approvals"], holds=mixed["holds"], calendar=mixed["calendar"], gaps=mixed["gaps"],
               sources=mixed["sources"])
    assert res.status is ResultStatus.HELD  # foreign rows are refused, not silently merged
    cards = sc.decision_card_view(_scope(), meas, mixed["executions"], mixed["approvals"], mixed["holds"],
                                  mixed["calendar"], mixed["gaps"], "2026-12-19")
    assert OTHER not in json.dumps(cards)
    stream = sc.activity_view(_scope(), mixed["events"], mixed["sources"], AS_OF)
    assert all(i["execution_id"] == "e-ok" for i in stream["items"]) and len(stream["items"]) == 1


# ---- step 3: A04 O04 -------------------------------------------------------------------------------------
def _cards(c, scope=None):
    scope = scope or _scope()
    meas = _measures(c, scope)
    return _run("A04", scope=scope, measures=meas, executions=c["executions"], approvals=c["approvals"],
                holds=c["holds"], calendar=c["calendar"], gaps=c["gaps"], today=c["today"])


def test_cards_link_real_records_and_never_act():
    res = _cards(_collected())
    assert res.status is ResultStatus.COMPLETED
    cards = res.output.cards
    kinds = [c["kind"] for c in cards]
    assert sorted(kinds) == sorted(["APPROVAL_PENDING", "POLICY_HOLD", "FAILURE", "THIN_KNOWLEDGE", "EVIDENCE_GAP",
                                    "CONTENT_PRIORITY"])
    for c in cards:
        assert c["record"]["id"] and c["performs_action"] is False and c["authority"] == "human_decides"
        assert c["required_human_action"] and c["console_path"].startswith("/")
    by = {c["kind"]: c for c in cards}
    assert by["APPROVAL_PENDING"]["record"] == {"kind": "approval", "id": "ap-1", "level": "sandbox_review"}
    assert by["POLICY_HOLD"]["record"]["policy_version"] == 3 and "v3" in by["POLICY_HOLD"]["basis"]
    assert by["FAILURE"]["record"]["failure_class"] == "TIMEOUT" and "never retries" in by["FAILURE"][
        "required_human_action"]
    assert by["CONTENT_PRIORITY"]["record"]["id"] == "ce-1"  # past entries are not priorities
    assert "Stored priority 2" in by["CONTENT_PRIORITY"]["detail"]
    # a hold without a versioned policy or a pending approval without a record is dropped, never shown as real
    c2 = _collected()
    c2["holds"][0]["policy_version"] = None
    c2["approvals"][0]["approval_id"] = ""
    res2 = _cards(c2)
    assert res2.output.dropped_without_record == 2
    assert {"POLICY_HOLD", "APPROVAL_PENDING"}.isdisjoint({c["kind"] for c in res2.output.cards})
    # the views are pure: computing cards never changes the records (no approval, release, retry or publish)
    c3 = _collected()
    before = copy.deepcopy(c3)
    _cards(c3)
    assert c3 == before
    # a client gets no cards at all
    client = sc.decision_card_view(_scope("client"), {}, c3["executions"], c3["approvals"], c3["holds"],
                                   c3["calendar"], c3["gaps"], "2026-12-19")
    assert client["cards"] == []


def test_cards_order_is_a_fixed_rule_not_a_score():
    cards = _cards(_collected()).output.cards
    sev = [c["severity"] for c in cards]
    assert sev == sorted(sev, key=sc.SEVERITY_ORDER.__getitem__)
    blocking = [c for c in cards if c["severity"] == "BLOCKING"]
    assert [c["record_at"] for c in blocking] == sorted(c["record_at"] for c in blocking)  # oldest first
    assert not any("score" in c for c in cards)


# ---- step 4: A45 C045 ------------------------------------------------------------------------------------
def test_stream_labels_stale_empty_and_disconnected():
    c = _collected()
    res = _run("A45", scope=_scope(), events=c["events"], sources=c["sources"], as_of=AS_OF)
    o = res.output
    assert o.stream_status == "VERIFIED" and o.live_nodes == () and o.live_telemetry is False and o.sample is False
    assert "not a live telemetry feed" in o.label and all(i["recorded"] for i in o.items)
    stale = _collected(events_last="2026-12-10T08:00:00.000Z")
    s = _run("A45", scope=_scope(), events=stale["events"], sources=stale["sources"], as_of=AS_OF)
    assert s.output.stream_status == "STALE" and "2026-12-10T08:00:00.000Z" in s.output.label
    assert s.output.last_seen_at == "2026-12-10T08:00:00.000Z" and s.warnings
    empty = _collected(events_last=None)
    assert _run("A45", scope=_scope(), events=[], sources=empty["sources"], as_of=AS_OF).output.stream_status == "EMPTY"
    down = _collected(events_readable=False)
    d = _run("A45", scope=_scope(), events=down["events"], sources=down["sources"], as_of=AS_OF)
    assert d.output.stream_status == "DISCONNECTED" and d.output.items == ()  # nothing fabricated
    with pytest.raises(ValueError):  # the output model refuses any live node
        sc.StreamOutput(**{**o.model_dump(), "live_nodes": ("node-1",)})


# ---- step 5: A37 C050 ------------------------------------------------------------------------------------
def _report(c, scope=None):
    scope = scope or _scope()
    meas = _measures(c, scope)
    cards = sc.decision_card_view(scope, meas, c["executions"], c["approvals"], c["holds"], c["calendar"], c["gaps"],
                                  c["today"])
    stream = sc.activity_view(scope, c["events"], c["sources"], c["as_of"])
    return _run("A37", scope=scope, measures=meas, cards=cards, stream=stream)


def test_client_view_is_the_approved_subset_only():
    res = _report(_collected())
    cv = res.output.client_view
    assert {m["measure_id"] for m in cv["measures"]} == set(sc.CLIENT_MEASURES)
    raw = json.dumps(cv)
    for secret in ("timed out", "prohibited phrase", "e-fail", "ap-1", "fabricated facts", "W09"):
        assert secret not in raw  # no rationale, identifiers or failure detail in the client subset
    assert {e["kind"] for e in res.output.exceptions} == {"POLICY_HOLD", "FAILURE"}  # internal only


def test_report_is_held_for_a_human():
    res = _report(_collected())
    assert res.status is ResultStatus.NEEDS_REVIEW and res.output.decision == "HOLD_FOR_HUMAN_APPROVAL"
    assert res.output.requires_approval is True and all(res.output.checks.values())
    denied = _report(_collected(), scope=_scope(audience=None))
    assert denied.status is ResultStatus.HELD and denied.output.client_view["measures"] == []


# ---- planning, chain, finalize -----------------------------------------------------------------------------
def _params(**over):
    base = {"trigger": "routine_reporting_window", "window_days": 7, "audience": "team",
            "requester_roles": ("publisher",), "tenant_wide": False}
    return CockpitParams(**{**base, **over})


def _req(**over):
    return ObjectiveRequest(objective="Prepare the decision cockpit report for brand b (routine_reporting_window)",
                            brand_id=B, platform="cockpit", channel_id="cockpit", format="report",
                            cockpit=_params(**over))


def _ctx(req, collected=None):
    channel = {"channels": [{"channel_id": "b-youtube-1", "platform": "youtube", "label": "YT", "live_enabled": False}]}
    cpar = req.cockpit
    items = (ContextItem(key="channel", status=ContextStatus.AVAILABLE, value=channel, source="config",
                         trust=Trust.SYSTEM),
             ContextItem(key="brand_policy", status=ContextStatus.AVAILABLE, value={"version": 0, "rules": []},
                         source="db", trust=Trust.SYSTEM),
             ContextItem(key="cockpit_request", status=ContextStatus.AVAILABLE,
                         value={"trigger": cpar.trigger, "window_days": cpar.window_days, "audience": cpar.audience,
                                "requester_roles": list(cpar.requester_roles), "tenant_wide": cpar.tenant_wide},
                         source="request", trust=Trust.SYSTEM),
             ContextItem(key="cockpit_sources", status=ContextStatus.AVAILABLE, value=collected or _collected(),
                         source="db", trust=Trust.SYSTEM))
    return ExecutionContext(context_version="c" * 64, scope=Scope(tenant_id="t", brand_id=B, property_id=None),
                            actor_id="user:editor", items=items, missing=(), policies=())


def test_w19_plan_routes_five_executable_steps(reg):
    req = _req()
    obj = normalize(req)
    assert obj.intent.intent.value == "COCKPIT"
    plan = Planner(reg).plan(obj, _ctx(req))
    assert plan.workflow_id == "W19" and validate_plan(plan, reg).valid
    assert [(s.role_id, s.capability_id) for s in plan.steps] == [
        ("A46", "O46"), ("A38", "C048"), ("A04", "O04"), ("A45", "C045"), ("A37", "C050")]
    assert all(s.disposition is StepDisposition.EXECUTE and s.max_units == 0 for s in plan.steps)
    a38 = plan.steps[1].routing
    rejected = {r.capability_id: r.reason for r in a38.rejected}
    for cap in sc.PROVIDER_ANALYTICS_CAPS:  # platform analytics need provider data: never routed
        assert cap in rejected and "does not match" in rejected[cap]
    assert plan.approval.level == "sandbox_review" and "creator cannot approve itself (R16-02)" in plan.approval.reasons
    with pytest.raises(ValueError):  # platform cockpit is used exactly for cockpit requests
        ObjectiveRequest(objective="x" * 5, brand_id=B, platform="youtube", channel_id="c", cockpit=_params())
    with pytest.raises(ValueError):
        ObjectiveRequest(objective="x" * 5, brand_id=B, platform="cockpit", channel_id="cockpit")


class FakeConn:
    def __init__(self, log):
        self.log = log

    def execute(self, stmt, params=None):
        self.log.append({"sql": str(stmt), **(params or {})})


class FakeBrain:
    def __init__(self):
        self.inserts: list = []
        log = self.inserts

        class DB:
            @contextmanager
            def scoped(self, t, b=None):
                yield FakeConn(log)

        self.db = DB()


def _chain(reg, req, ctx=None):
    ctx = ctx or _ctx(req)
    plan = Planner(reg).plan(normalize(req), ctx)
    prior: dict = {}
    for s in plan.steps:
        impl = reg.implementation(s.role_id, s.capability_id, "W19")
        by_role = {x.role_id: prior.get(x.step_id) for x in plan.steps}
        res = impl.handler(FakeRT(impl.tools), impl.input_model.model_validate(cp.w19_inputs(plan, s, ctx, by_role)))
        prior[s.step_id] = res.output.model_dump(mode="json")
        if res.status is ResultStatus.HELD:
            return plan, prior, res
    return plan, prior, None


ROW = {"execution_id": "55555555-5555-4555-8555-555555555555", "tenant_id": "t", "brand_id": B,
       "correlation_id": "c", "property_id": None, "actor_id": "user:editor"}


def test_w19_chain_and_finalize(reg):
    plan, prior, held = _chain(reg, _req())
    assert held is None, held.warnings if held else None
    role_out = {s.role_id: prior[s.step_id] for s in plan.steps}
    brain = FakeBrain()
    st_, fields, detail = cp.finalize_w19(brain, ROW, plan, role_out)
    res = fields["result"]
    assert st_ == "AWAITING_APPROVAL" and res["kind"] == "cockpit_report" and res["published"] is False
    assert res["performs_actions"] is False and res["synthetic"] is True
    ins = brain.inserts[0]
    assert ins["au"] == "user:editor" and "'PENDING'" in ins["sql"] and "'SYNTHETIC', true" in ins["sql"]
    assert ins["h"] == res["payload_sha256"] == detail["asset_sha256"]
    assert json.loads(res["payload"]) == res["client_view"]
    out = cp.on_cockpit_decision({"result": res}, "user:approver", "GO")
    assert out["client_visible"] is True and out["sent_externally"] is False
    bad = {**role_out, "A38": {**role_out["A38"], "measures_sha256": "0" * 64}}
    st2, f2, _ = cp.finalize_w19(FakeBrain(), ROW, plan, bad)
    assert st2 == "HELD" and "hash chain" in f2["failure"]["message"]


def test_w19_chain_stops_for_client_and_foreign_rows(reg):
    _, prior, held = _chain(reg, _req(audience="client", requester_roles=("client_viewer",)))
    assert held is not None and "s2" not in prior
    mixed = _collected()
    mixed["executions"] = mixed["executions"] + _collected(brand=OTHER)["executions"]
    req = _req()
    _, prior2, held2 = _chain(reg, req, _ctx(req, mixed))
    assert held2 is not None and prior2["s1"]["decision"] == "DENY" and "s2" not in prior2


# ---- snapshot (collection stubbed) and API models ---------------------------------------------------------
def _p(roles, brand=B):
    return Principal(actor_id="user:x", roles=frozenset(roles), scope=Scope(tenant_id="t", brand_id=brand,
                                                                           property_id=None))


def test_snapshot_internal_and_client_paths(monkeypatch):
    from brain_nexus.sandbox import models as m

    approved_view = {"brand_id": B, "window_days": 7, "as_of": AS_OF, "measures": [], "stream_status": "VERIFIED",
                     "data_last_seen_at": AS_OF, "excluded": ["decision cards"], "synthetic": True}
    reports = [{"execution_id": "r2", "status": "AWAITING_APPROVAL", "approval_id": "a2", "decision": "PENDING",
                "result": {"client_view": {**approved_view, "window_days": 30}}, "created_at": None},
               {"execution_id": "r1", "status": "AWAITING_APPROVAL", "approval_id": "a1", "decision": "GO",
                "result": {"client_view": approved_view}, "created_at": None}]
    monkeypatch.setattr(cp, "collect", lambda *a, **k: _collected())
    monkeypatch.setattr(cp, "latest_reports", lambda *a, **k: reports)
    internal = cp.snapshot(None, _p({"publisher"}), "team", B)
    m.CockpitSnapshotOut.model_validate(internal)
    assert internal["client_view_status"] == "PREVIEW_NOT_APPROVED" and internal["decision_cards"]
    assert internal["activity_stream"]["stream_status"] == "VERIFIED"
    client = cp.snapshot(None, _p({"client_viewer"}), "client", B)
    m.CockpitSnapshotOut.model_validate(client)
    assert client["client_view"] == approved_view and client["client_view_status"] == "APPROVED"  # the GO one only
    assert client["measures"] == [] and client["decision_cards"] == [] and client["activity_stream"] is None
    assert client["last_report"] is None and client["exceptions"] == []
    monkeypatch.setattr(cp, "latest_reports", lambda *a, **k: reports[:1])  # nothing approved yet
    none = cp.snapshot(None, _p({"client_viewer"}), "client", B)
    assert none["client_view"] is None and none["client_view_status"] == "NONE_APPROVED"


def test_report_summary_matches_the_api_model(reg):
    from brain_nexus.sandbox import models as m
    from brain_nexus.sandbox.cockpit_router import report_summary

    plan, prior, _ = _chain(reg, _req())
    role_out = {s.role_id: prior[s.step_id] for s in plan.steps}
    _, fields, _ = cp.finalize_w19(FakeBrain(), ROW, plan, role_out)
    steps = [{"capability_id": s.capability_id, "output": prior[s.step_id]} for s in plan.steps]
    view = {"execution_id": "e1", "status": "AWAITING_APPROVAL", "spec_workflow_id": "W19", "approval_id": "a1",
            "result": fields["result"], "failure": None, "steps": steps, "created_at": AS_OF}
    m.CockpitReportResult.model_validate(report_summary(view, "PENDING"))
    held = {**view, "status": "HELD", "result": None, "approval_id": None,
            "failure": {"failure_class": "OUTPUT_INVALID", "message": "x"}}
    m.CockpitReportResult.model_validate(report_summary(held))
