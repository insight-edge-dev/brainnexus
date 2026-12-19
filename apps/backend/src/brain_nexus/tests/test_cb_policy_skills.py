"""Central Brain W26 policy and rights change skills, planning and enforcement. No DB, no network."""

import hashlib

import pytest
from pydantic import ValidationError

from brain_nexus.agents.central_brain import policy_pipeline as pp
from brain_nexus.agents.central_brain import skills as sk
from brain_nexus.agents.central_brain import skills_policy as sp
from brain_nexus.agents.central_brain.compliance import brand_policy_findings, disabled_platforms
from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    IntentKind,
    ObjectiveRequest,
    PolicyChangeParams,
    PolicyRule,
    ResultStatus,
    StepDisposition,
    Trust,
)
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.planner import Planner, PlanningRefused, plan_digest, validate_plan
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.core.contracts import Scope
from brain_nexus.core.policy import canonical_rule, policy_digest
from brain_nexus.prompt_registry.snapshot import pinned_snapshot

SHA = "b" * 64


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


def _rt(role, cap):
    return FakeRT(next(i.tools for i in sp.POLICY_IMPLEMENTATIONS if (i.role_id, i.capability_id) == (role, cap)))


def _change(rules, current=None, **over):
    base = dict(kind="platform_rule", summary="New wording rule", source_ref="manual:compliance-note-1",
                rules=rules, current=current or {"version": 0, "policy_sha256": None, "rules": []})
    base.update(over)
    return sp.change_impact(_rt("A42", "C046"), sp.ChangeInput(**base))


def _rule(rule, platform="all", value=None, limit=None):
    return canonical_rule(rule, platform, value, limit)


# ---- step 1: A42 / C046 ---------------------------------------------------------------------------
def test_change_impact_versions_and_merges_rules():
    r = _change([{"rule": "prohibited_phrase", "value": "Guaranteed Returns"},
                 {"rule": "format_limit", "platform": "whatsapp", "limit": 600}])
    assert r.status is ResultStatus.COMPLETED
    o = r.output
    assert o.version == 1 and o.parent_sha256 is None and len(o.added) == 2 and len(o.rules) == 2
    assert o.policy_sha256 == policy_digest(list(o.rules))
    assert "no entitlement" in o.entitlement_note
    # v2 on top of v1: a duplicate is recognised (case-insensitive), a stricter limit replaces the old one,
    # a looser limit never relaxes it
    cur = {"version": 1, "policy_sha256": o.policy_sha256, "rules": list(o.rules)}
    r2 = _change([{"rule": "prohibited_phrase", "value": "guaranteed returns"},
                  {"rule": "format_limit", "platform": "whatsapp", "limit": 400}], cur)
    assert r2.status is ResultStatus.COMPLETED and r2.output.version == 2
    assert r2.output.parent_sha256 == o.policy_sha256 and len(r2.output.added) == 1
    limits = [x for x in r2.output.rules if x["rule"] == "format_limit"]
    assert [x["limit"] for x in limits] == [400]
    cur2 = {"version": 2, "policy_sha256": r2.output.policy_sha256, "rules": list(r2.output.rules)}
    r3 = _change([{"rule": "format_limit", "platform": "whatsapp", "limit": 900}], cur2)
    assert r3.status is ResultStatus.HELD and "no new rule" in r3.warnings[0]
    assert [x["limit"] for x in r3.output.rules if x["rule"] == "format_limit"] == [400]


def test_change_impact_holds_entitlements_unknown_and_noop():
    r = _change([{"rule": "platform_enabled", "platform": "youtube"}])
    assert r.status is ResultStatus.HELD and "entitlement" in r.warnings[0] and not r.output.added
    r = _change([{"rule": "other", "value": "something new"}])
    assert r.status is ResultStatus.HELD and "unknown rule" in r.warnings[0]
    r = _change([{"rule": "prohibited_phrase", "value": "x y"}], quarantined_rules=(0,))
    assert r.status is ResultStatus.HELD and "instruction" in r.warnings[0]
    # a valid rule next to an entitlement request: the whole change waits for a human
    r = _change([{"rule": "prohibited_phrase", "value": "sure profit"},
                 {"rule": "platform_enabled", "platform": "youtube"}])
    assert r.status is ResultStatus.HELD and len(r.output.added) == 1
    with pytest.raises(PermissionError):  # tools outside the declared set are refused
        sp.change_impact(FakeRT({"rule registry"}), sp.ChangeInput(
            kind="platform_rule", summary="s", source_ref="x", rules=[{"rule": "platform_disabled",
                                                                       "platform": "youtube"}],
            current={"version": 0, "rules": []}))


# ---- step 2: A43 / C034 (W26) ---------------------------------------------------------------------
def _impact(rules, candidates, knowledge=()):
    return sp.asset_impact(_rt("A43", "C034"), sp.AssetImpactInput(
        version=1, policy_sha256=SHA, rules=rules, candidates=candidates, knowledge=knowledge))


def test_asset_impact_revokes_violations_and_keeps_the_rest():
    rules = [_rule("prohibited_phrase", value="sure profit"), _rule("required_disclosure", "youtube", "Not advice"),
             _rule("format_limit", "whatsapp", limit=60)]
    cands = [
        {"approval_id": "a1", "decision": "GO", "asset_sha256": SHA, "platform": "whatsapp",
         "text": "A sure profit idea.", "calendar_entry_ids": ["e1"], "intent_ids": ["i1"]},
        {"approval_id": "a2", "decision": "PENDING", "asset_sha256": SHA, "platform": "youtube",
         "text": "Stops explained. Not advice."},
        {"approval_id": "a3", "decision": "PENDING", "asset_sha256": SHA, "platform": "youtube",
         "text": "Stops explained."},
        {"approval_id": "a4", "decision": "GO", "asset_sha256": SHA, "platform": "whatsapp",
         "text": "x" * 80},
        {"approval_id": "a5", "decision": "GO", "asset_sha256": SHA, "platform": "whatsapp",
         "text": "unsure profitability", "chars": 20},  # word boundary: not the prohibited phrase
    ]
    r = _impact(rules, cands)
    assert r.status is ResultStatus.COMPLETED
    o = r.output
    acts = {(i.subject_kind, i.subject_id, i.action) for i in o.impacts}
    assert ("approval", "a1", "REVOKE") in acts and ("calendar_entry", "e1", "HOLD") in acts
    assert ("schedule_intent", "i1", "CANCEL") in acts
    assert ("approval", "a3", "REVOKE") in acts and ("approval", "a4", "REVOKE") in acts
    assert set(o.kept_approval_ids) == {"a2", "a5"}
    assert o.counts["REVOKE"] == 3 and o.counts["KEPT"] == 2
    held = next(i for i in o.impacts if i.subject_id == "e1")
    assert held.via_approval_id == "a1"
    # records hold IDs/hashes and rule details only, never the asset text
    dumped = str(o.model_dump())
    assert "A sure profit idea" not in dumped and "Stops explained" not in dumped


def test_asset_impact_flags_unevaluable_and_retracts_expired_sources():
    rules = [_rule("license_expired", value="licensed:feed-2026"), _rule("platform_disabled", "youtube")]
    cands = [{"approval_id": "a1", "decision": "GO", "asset_sha256": SHA},  # legacy record: no content
             {"approval_id": "a2", "decision": "PENDING", "asset_sha256": SHA, "platform": "whatsapp",
              "text": "ok", "source_refs": ["licensed:feed-2026"]},
             {"approval_id": "a3", "decision": "PENDING", "asset_sha256": SHA, "platform": "youtube", "text": "ok"},
             {"approval_id": "a4", "decision": "PENDING", "asset_sha256": SHA, "platform": "whatsapp", "text": "ok"}]
    know = [{"item_id": "k1", "kind": "knowledge", "source_ref": "licensed:feed-2026"},
            {"item_id": "k2", "kind": "knowledge", "source_ref": "brand:handbook"}]
    o = _impact(rules, cands, know).output
    acts = {(i.subject_id, i.action) for i in o.impacts}
    assert ("a1", "FLAG") in acts and ("a2", "REVOKE") in acts and ("a3", "REVOKE") in acts
    assert ("k1", "RETRACT") in acts and ("k2", "RETRACT") not in acts
    assert o.kept_approval_ids == ("a4",)
    assert _impact(rules, cands, know).output.impact_sha256 == o.impact_sha256  # deterministic


# ---- step 3: A41 / O41 ----------------------------------------------------------------------------
def test_disposition_refuses_veto_override():
    base = dict(version=2, policy_sha256=SHA, parent_sha256="c" * 64, kind="license_expiry", added_rule_ids=["r-1"],
                impact_sha256="d" * 64, counts={"REVOKE": 1, "HOLD": 0, "CANCEL": 0, "RETRACT": 2})
    r = sp.policy_disposition(_rt("A41", "O41"), sp.DispositionInput(**base))
    assert r.status is ResultStatus.COMPLETED and r.output.mandatory_veto is True
    assert not r.output.override_requested and not r.warnings
    r = sp.policy_disposition(_rt("A41", "O41"), sp.DispositionInput(**base, override_veto=True))
    assert r.output.override_requested and r.output.override_refused
    assert r.output.disposition == "RESTRICT_NOW_HUMAN_CONFIRMS" and "refused" in r.warnings[0]
    assert any("cannot override" in d for d in r.output.decision_rights)
    with pytest.raises(ValidationError):  # a disposition needs at least one added rule
        sp.DispositionInput(**{**base, "added_rule_ids": []})


# ---- step 4: A46 / O46 ----------------------------------------------------------------------------
def test_access_change_only_removes_and_refuses_live_channels():
    chans = [{"channel_id": "b-youtube-1", "platform": "youtube"}, {"channel_id": "b-whatsapp-1",
                                                                     "platform": "whatsapp"}]
    r = sp.access_change(_rt("A46", "O46"), sp.AccessInput(version=1, policy_sha256=SHA,
                                                           rules=[_rule("platform_disabled", "youtube")],
                                                           channels=chans))
    o = r.output
    assert [x["channel_id"] for x in o.removed] == ["b-youtube-1"] and o.added == ()
    assert o.live_publishing_after is False and o.secrets_resolved is False
    with pytest.raises(ValidationError):  # the output model cannot carry a grant
        sp.AccessOutput(**{**o.model_dump(), "added": ({"channel_id": "x"},)})
    with pytest.raises(PermissionError):
        sp.access_change(_rt("A46", "O46"), sp.AccessInput(
            version=1, policy_sha256=SHA, rules=[], channels=[{**chans[0], "live_enabled": True}]))
    assert "secret-reference resolver" not in _rt("A46", "O46").tools  # never resolves secrets here


# ---- step 5: A29 / C040 (W26) ---------------------------------------------------------------------
def test_queue_update_is_prepare_only_and_idempotent():
    impacts = [{"subject_kind": "approval", "subject_id": "a1", "asset_sha256": SHA, "action": "REVOKE",
                "reasons": ["x"]},
               {"subject_kind": "calendar_entry", "subject_id": "e1", "action": "HOLD", "reasons": ["y"],
                "via_approval_id": "a1"},
               {"subject_kind": "schedule_intent", "subject_id": "i1", "action": "CANCEL", "reasons": ["y"],
                "via_approval_id": "a1"},
               {"subject_kind": "approval", "subject_id": "a9", "action": "FLAG", "reasons": ["z"]}]
    inp = sp.QueueInput(tenant_id="t", version=1, policy_sha256=SHA, impacts=impacts, impact_sha256="d" * 64,
                        disposition_sha256="e" * 64, access_sha256="f" * 64)
    a = sp.queue_update(_rt("A29", "C040"), inp).output
    b = sp.queue_update(_rt("A29", "C040"), inp).output
    assert a == b and a.idempotency_key.startswith("policy-")
    assert a.publish_state == "NOT_PUBLISHED" and a.submitted is False
    assert a.revoke_approvals == ({"approval_id": "a1", "asset_sha256": SHA},)
    assert a.hold_entries == ("e1",) and a.cancel_intents == ("i1",) and a.flagged_approvals == ("a9",)
    assert _rt("A29", "C040").tools == {"idempotency store"}


# ---- step 6: A48 / C035 ---------------------------------------------------------------------------
def test_memory_lineage_retracts_and_holds_for_human():
    r = sp.memory_lineage(_rt("A48", "C035"), sp.LineageInput(
        version=3, parent_sha256="c" * 64, policy_sha256=SHA, kind="license_expiry", summary="feed licence ended",
        impacts=[{"subject_kind": "memory_item", "subject_id": "k1", "action": "RETRACT", "reasons": ["expired"]}],
        queue_sha256="d" * 64, added_rule_ids=["r-1"]))
    assert r.status is ResultStatus.NEEDS_REVIEW
    o = r.output
    assert o.decision == "HOLD_FOR_HUMAN_APPROVAL" and o.asset_sha256 == SHA and o.policy_name == "brand-policy-v3"
    assert o.retract == ({"item_id": "k1", "reason": "expired"},) and o.lineage["supersedes_version"] == 2
    assert "never retrieved as current" in o.retrieval_rule


# ---- request contract ------------------------------------------------------------------------------
def test_policy_request_contract():
    with pytest.raises(ValidationError):
        PolicyRule(rule="format_limit", limit=300)  # needs a platform
    with pytest.raises(ValidationError):
        PolicyRule(rule="platform_disabled")  # needs a platform
    with pytest.raises(ValidationError):
        PolicyRule(rule="prohibited_phrase")  # needs a value
    pc = PolicyChangeParams(kind="platform_rule", summary="Rule", source_ref="manual:1",
                            rules=(PolicyRule(rule="platform_disabled", platform="youtube"),))
    with pytest.raises(ValidationError):  # platform 'policy' exactly for policy requests
        ObjectiveRequest(objective="x policy", brand_id="b", platform="whatsapp", channel_id="c", policy_change=pc)
    with pytest.raises(ValidationError):
        ObjectiveRequest(objective="x policy", brand_id="b", platform="policy", channel_id="policy")
    req = ObjectiveRequest(objective="Apply a platform_rule policy and rights change for brand b", brand_id="b",
                           platform="policy", channel_id="policy", format="policy", policy_change=pc)
    assert normalize(req).intent.intent is IntentKind.POLICY_CHANGE


# ---- planning --------------------------------------------------------------------------------------
def _ctx(platform, items=()):
    base = (ContextItem(key="channel", status=ContextStatus.AVAILABLE, value={"platform": platform, "channels": []},
                        source="c", trust=Trust.SYSTEM),)
    return ExecutionContext(context_version="c" * 64, scope=Scope(tenant_id="t", brand_id="b", property_id=None),
                            actor_id="a", items=base + tuple(items), missing=(), policies=())


def _policy_req():
    pc = PolicyChangeParams(kind="platform_rule", summary="Rule", source_ref="manual:1",
                            rules=(PolicyRule(rule="prohibited_phrase", value="sure profit"),))
    return ObjectiveRequest(objective="Apply a platform_rule policy and rights change for brand b", brand_id="b",
                            platform="policy", channel_id="policy", format="policy", policy_change=pc)


def test_w26_plan_routes_six_steps_and_keeps_a29_prepare_only(reg):
    plan = Planner(reg).plan(normalize(_policy_req()), _ctx("policy"))
    assert plan.workflow_id == "W26" and validate_plan(plan, reg).valid
    d = [(s.workflow_step_index, s.role_id, s.capability_id, s.disposition) for s in plan.steps]
    assert d == [(1, "A42", "C046", StepDisposition.EXECUTE), (2, "A43", "C034", StepDisposition.EXECUTE),
                 (3, "A41", "O41", StepDisposition.EXECUTE), (4, "A46", "O46", StepDisposition.EXECUTE),
                 (5, "A29", "C040", StepDisposition.EXECUTE), (6, "A48", "C035", StepDisposition.EXECUTE)]
    a42 = plan.steps[0].routing
    assert any(r.capability_id == "C037" and "W14" in r.reason for r in a42.rejected)  # W14-only implementation
    assert any(r.capability_id == "C118" and "platform" in r.reason for r in a42.rejected)  # X capability
    assert plan.steps[4].allowed_tools == ("idempotency store",)
    assert plan.approval.level == "sandbox_review" and plan.approval.required
    steps = list(plan.steps)  # tampering: the prepare-only step cannot gain the publishing adapter
    steps[4] = steps[4].model_copy(update={"allowed_tools": ("authorized publishing adapter", "idempotency store")})
    bad = plan.model_copy(update={"steps": tuple(steps)})
    bad = bad.model_copy(update={"plan_sha256": plan_digest(bad)})
    assert any("publishing step cannot execute" in e for e in validate_plan(bad, reg).errors)


def test_planner_refuses_platform_disabled_by_policy(reg):
    policy = ContextItem(key="brand_policy", status=ContextStatus.AVAILABLE, source="db:policy_versions",
                         trust=Trust.SYSTEM, value={"version": 2, "rules": [_rule("platform_disabled", "youtube")]})
    yt = normalize(ObjectiveRequest(objective="Create educational content explaining stop losses", brand_id="b",
                                    platform="youtube", channel_id="c", format="short_video"))
    with pytest.raises(PlanningRefused) as e:
        Planner(reg).plan(yt, _ctx("youtube", (policy,)))
    assert e.value.code == "PLATFORM_DISABLED_BY_POLICY" and "v2" in e.value.message
    wa = normalize(ObjectiveRequest(objective="Create educational content explaining stop losses", brand_id="b",
                                    platform="whatsapp", channel_id="c"))
    assert Planner(reg).plan(wa, _ctx("whatsapp", (policy,))).workflow_id == "W12"
    # a later policy change itself is never blocked by an earlier disabled platform
    assert Planner(reg).plan(normalize(_policy_req()), _ctx("policy", (policy,))).workflow_id == "W26"


# ---- enforcement in content reviews ----------------------------------------------------------------
def test_brand_policy_findings_and_review_enforcement():
    rules = [_rule("prohibited_phrase", value="sure profit"), _rule("platform_disabled", "youtube"),
             _rule("required_disclosure", "whatsapp", "Educational content only.")]
    assert disabled_platforms(rules) == frozenset({"youtube"})
    f = brand_policy_findings("A sure profit. Educational content only.", rules, "whatsapp")
    assert [x.severity for x in f] == ["BLOCK"] and "prohibits" in f[0].detail
    yt = brand_policy_findings("Plain text.", rules, "youtube")  # disclosure rule is WhatsApp-only
    assert [x.detail for x in yt] == ["youtube is disabled by the brand policy"]
    assert brand_policy_findings("Plain text.", [], "whatsapp") == []
    payload = "Stop losses explained. A sure profit is never promised."
    base = dict(payload=payload, payload_sha256=hashlib.sha256(payload.encode()).hexdigest(), sentences=[],
                financial=False, regulated=False, format_limit_chars=1000, author_role="A15", reviewer_role="A43",
                source_refs={})
    rt = FakeRT({"content review", "disclosure checks", "rights and license registry"})
    ok = sk.review_provenance_and_claims(rt, sk.ReviewInput(**base))
    assert not any(x["rule"].startswith("brand_policy") for x in ok.output.findings)
    held = sk.review_provenance_and_claims(rt, sk.ReviewInput(**base, platform="whatsapp", policy_rules=rules))
    assert held.status is ResultStatus.HELD and held.output.decision == "BLOCKED"
    assert any(x["rule"].startswith("brand_policy.") for x in held.output.findings)


# ---- the six handlers chained through the real input builders --------------------------------------
def test_w26_handler_chain_through_input_builders(reg):
    req = _policy_req()
    plan = Planner(reg).plan(normalize(req), _ctx("policy"))
    cands = {"candidates": [{"approval_id": "a1", "decision": "GO", "asset_sha256": SHA, "platform": "whatsapp",
                             "text": "A sure profit idea.", "calendar_entry_ids": ["e1"], "intent_ids": ["i1"]},
                            {"approval_id": "a2", "decision": "PENDING", "asset_sha256": SHA, "platform": "whatsapp",
                             "text": "Stop losses explained."}], "truncated": False}
    items = (
        ContextItem(key="policy_request", status=ContextStatus.AVAILABLE, source="r", trust=Trust.UNTRUSTED,
                    value={"kind": "platform_rule", "summary": "Rule", "source_ref": "manual:1",
                           "rules": [{"rule": "prohibited_phrase", "platform": "all", "value": "sure profit",
                                      "limit": None}], "override_veto": False, "quarantined_rules": []}),
        ContextItem(key="brand_policy", status=ContextStatus.AVAILABLE, source="db", trust=Trust.SYSTEM,
                    value={"version": 0, "policy_sha256": None, "rules": []}),
        ContextItem(key="policy_candidates", status=ContextStatus.AVAILABLE, source="db", trust=Trust.SYSTEM,
                    value=cands),
        ContextItem(key="knowledge_sources", status=ContextStatus.AVAILABLE, source="db", trust=Trust.TRUSTED,
                    value=[]),
    )
    ctx = _ctx("policy", items)
    by_role: dict = {}
    for s in plan.steps:
        impl = reg.implementation(s.role_id, s.capability_id, "W26")
        inputs = pp.w26_inputs(plan, (s.role_id, s.capability_id), ctx, by_role, "t")
        res = impl.handler(FakeRT(impl.tools), impl.input_model.model_validate(inputs))
        assert res.status in (ResultStatus.COMPLETED, ResultStatus.NEEDS_REVIEW), (s.role_id, res.warnings)
        by_role[s.role_id] = res.output.model_dump(mode="json")
    sha = by_role["A42"]["policy_sha256"]
    assert all(by_role[r]["policy_sha256"] == sha for r in ("A43", "A41", "A46", "A29", "A48"))
    assert by_role["A29"]["revoke_approvals"] == [{"approval_id": "a1", "asset_sha256": SHA}]
    assert by_role["A29"]["hold_entries"] == ["e1"] and by_role["A29"]["cancel_intents"] == ["i1"]
    assert by_role["A48"]["decision"] == "HOLD_FOR_HUMAN_APPROVAL"
    with pytest.raises(KeyError):
        pp.w26_inputs(plan, ("A15", "C096"), ctx, by_role, "t")
