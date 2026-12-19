"""Central Brain W20 context handoff skills, planning, T03 receiver checks and finalize. No DB, no network."""

from contextlib import contextmanager

import pytest
from pydantic import ValidationError

from brain_nexus.agents.central_brain import handoff_pipeline as hp
from brain_nexus.agents.central_brain import skills_handoff as sh
from brain_nexus.agents.central_brain.contracts import (
    ContextHandoffParams,
    ContextItem,
    ContextStatus,
    ExecutionContext,
    IntentKind,
    ObjectiveRequest,
    ResultStatus,
    StepDisposition,
    Trust,
)
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.planner import Planner, plan_digest, validate_plan
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.agents.handoff.repository import HandoffConflict
from brain_nexus.core.contracts import Scope
from brain_nexus.prompt_registry.snapshot import pinned_snapshot

SHA = "a" * 64
T = "2026-12-19T10:00:00.000Z"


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


def _rt(role):
    return FakeRT(next(i.tools for i in sh.HANDOFF_IMPLEMENTATIONS if i.role_id == role))


def _mem(item_id, kind="knowledge", brand="b", status="active", trust="trusted", current=True, title="", tags=(),
         secret=False, sha=None, created=T):
    return {"item_id": item_id, "brand_id": brand, "kind": kind, "title": title or f"{item_id} stop loss basics",
            "source_ref": f"src:{item_id}", "version": 1, "status": status, "trust": trust, "tags": list(tags),
            "content_sha256": sha or (item_id[0] * 64 if item_id[0] in "abcdef" else SHA), "created_at": created,
            "current": current, "secret_like": secret}


RECEIVER = {"workflow_id": "W12", "step_index": 1, "role_id": "A14", "registry_owner_id": "A14",
            "capability_ids": ["C018"], "allowed_tools": ["scoped knowledge retrieval"],
            "expected_output": "Editorial update brief", "gate": "No repetition."}
SUBJECT = {"kind": "calendar_entry", "subject_id": "e1", "found": True, "brand_id": "b", "platform": "whatsapp",
           "workflow_id": None, "status": "PLANNED", "version": 3, "topic": "stop loss orders",
           "approval_ids": ["p1"], "source_item_ids": ["k1"], "asset_sha256": None}
POLICY = {"version": 1, "policy_sha256": "c" * 64, "disabled_platforms": []}


def _passport_input(**over):
    base = {"stage": "passport", "scope": {"tenant_id": "t", "brand_id": "b", "property_id": None},
            "purpose": "Draft the stop loss explainer", "target_workflow_id": "W12", "due_date": "2026-12-24",
            "subject": SUBJECT, "decisions": [{"approval_id": "p1", "decision": "GO", "asset_sha256": SHA}],
            "memory": [_mem("k1"), _mem("k2", title="loss orders", tags=("stop",)), _mem("k9", title="unrelated")],
            "policy": POLICY, "receiver": RECEIVER,
            "versions": {"context_version": "d" * 64, "registry_sha256": "e" * 64}, "limit": 24}
    base.update(over)
    return sh.MemoryInput.model_validate(base)


def _passport(**over):
    return sh.memory_context(_rt("A48"), _passport_input(**over))


# ---- A48 / C035: Context Passport ------------------------------------------------------------------
def test_passport_scopes_classifies_and_excludes():
    memory = [_mem("k1"), _mem("x1", brand="other"), _mem("r1", status="retracted"), _mem("s1", current=False),
              _mem("q1", secret=True), _mem("z1", tags=("restricted",)),
              _mem("h1", kind="content_history", status="pending_approval", trust="quarantined"),
              _mem("f1", kind="feedback", status="approved", trust="quarantined"),
              _mem("c1", title="Rate card", sha="1" * 64), _mem("c2", title="Rate card", sha="2" * 64)]
    res = _passport(memory=memory)
    assert res.status is ResultStatus.COMPLETED
    pp = res.output.passport
    assert [s.item_id for s in pp.sources] == ["k1"] and pp.sources[0].essential
    assert {h.item_id for h in pp.hypotheses} == {"h1", "f1"}
    assert all(h.classification == "hypothesis" for h in pp.hypotheses)
    reasons = {e.item_id: e.reason for e in pp.excluded}
    assert "cross-brand" in reasons["x1"] and "retracted" in reasons["r1"] and "superseded" in reasons["s1"]
    assert "secret" in reasons["q1"] and "restricted" in reasons["z1"]
    assert "conflicting memoranda" in reasons["c1"] and "conflicting memoranda" in reasons["c2"]
    assert len(pp.conflicts) == 1 and set(pp.conflicts[0]["item_ids"]) == {"c1", "c2"}
    assert [d.approval_id for d in pp.decisions] == ["p1"] and pp.decisions[0].binding
    assert pp.next_owner == "A14" and pp.expected_output == "Editorial update brief" and not pp.transcript_used
    assert pp.versions["policy_sha256"] == "c" * 64 and pp.scope["niche_id"] is None
    assert res.output.asset_sha256 == pp.passport_sha256 and res.warnings  # the conflict ticket is reported
    again = _passport(memory=memory)
    assert again.output.passport.passport_sha256 == pp.passport_sha256  # deterministic


def test_passport_limit_keeps_essentials_and_holds_missing_subject():
    memory = [_mem("k1")] + [_mem(f"n{i}", title=f"stop loss note {i}") for i in range(10)]
    res = _passport(memory=memory, limit=4)
    pp = res.output.passport
    assert pp.sources[0].item_id == "k1" and pp.sources[0].essential  # essential link kept first (R09-05)
    assert len(pp.sources) + len(pp.hypotheses) + len(pp.decisions) <= 4 and pp.trimmed == 8
    # the essential links alone exceed the limit: hold instead of silently dropping one
    held = _passport(memory=memory, limit=1)
    assert held.status is ResultStatus.HELD and "R09-05" in held.warnings[0]
    missing = _passport(subject={**SUBJECT, "found": False})
    assert missing.status is ResultStatus.HELD and "R09-02" in missing.warnings[0]
    assert missing.output.decision == "HOLD"
    with pytest.raises(PermissionError):
        _passport(subject={**SUBJECT, "brand_id": "other"})
    gone = _passport(memory=[_mem("k1", status="retracted")])  # the subject's own source was revoked
    assert gone.output.passport.subject["blocked_sources"] == ["k1"] and "revalidate" in gone.warnings[0]


# ---- A46 / O46: authorized envelope ----------------------------------------------------------------
def _envelope(passport=None, receiver=None, policy=None):
    pp = passport or _passport().output.passport
    return sh.context_envelope(_rt("A46"), sh.EnvelopeInput.model_validate({
        "scope": {"tenant_id": "t", "brand_id": "b", "property_id": None}, "passport": pp.model_dump(mode="json"),
        "receiver": receiver or RECEIVER, "policy": policy or POLICY}))


def test_envelope_denies_by_default_and_refuses_unknown_receiver():
    pp = _passport(memory=[_mem("k1"), _mem("x1", brand="other"),
                           _mem("h1", kind="content_history", status="pending_approval",
                                trust="quarantined")]).output.passport
    env = _envelope(pp).output
    assert env.default == "deny" and env.added_grants == ()
    assert env.receiver_role_id == "A14" and env.receiver_capability_id == "C018"
    assert env.tools == ("scoped knowledge retrieval",)  # the receiver's own allowlist, unchanged
    uses = {r["ref"]: r["use"] for r in env.allowed_refs}
    assert uses["k1"] == "fact" and uses["h1"].startswith("hypothesis") and uses["p1"] == "binding"
    assert [d.item_id for d in env.denied_refs] == ["x1"]
    with pytest.raises(PermissionError, match="unknown receiver"):
        _envelope(pp, {**RECEIVER, "role_id": "A15"})
    with pytest.raises(PermissionError, match="unknown receiver"):
        _envelope(pp, {**RECEIVER, "role_id": None, "registry_owner_id": None})
    with pytest.raises(PermissionError, match="mapping"):
        _envelope(pp, {**RECEIVER, "capability_ids": []})
    with pytest.raises(ValidationError):  # the output model itself refuses an access expansion
        sh.EnvelopeOutput.model_validate({**env.model_dump(mode="json"), "added_grants": ["publishing adapter"]})


def test_envelope_blocks_revoked_subject_and_disabled_platform():
    revoked = _passport(decisions=[{"approval_id": "p1", "decision": "REVOKED", "asset_sha256": SHA,
                                    "revoked_reason": "policy v2"}]).output.passport
    with pytest.raises(PermissionError, match="R02-07"):
        _envelope(revoked)
    with pytest.raises(PermissionError, match="disabled by brand policy"):
        _envelope(policy={**POLICY, "disabled_platforms": ["whatsapp"]})
    pp = _passport().output.passport
    foreign = pp.model_copy(update={"scope": {**pp.scope, "brand_id": "other"}})
    with pytest.raises(PermissionError, match="scope"):
        _envelope(foreign)


# ---- A03 / O03: durable task record and receipt -----------------------------------------------------
PLAN = {"context_version": "d" * 64, "registry_sha256": "e" * 64, "workflow_id": "W20",
        "step_ids": ["s1", "s2", "s3", "s4", "s5"]}


def _task(stage, record=None, plan=None, passport=None, envelope=None):
    pp = passport or _passport().output.passport
    env = envelope or _envelope(pp).output
    return sh.task_handoff(_rt("A03"), sh.TaskInput.model_validate({
        "stage": stage, "task_id": "11111111-1111-5111-8111-111111111111", "originating_owner": "user:editor",
        "execution_id": "22222222-2222-4222-8222-222222222222", "passport": pp.model_dump(mode="json"),
        "envelope": env.model_dump(mode="json"), "receiver": RECEIVER, "plan": plan or PLAN,
        "record": record.model_dump(mode="json") if record else None}))


def test_task_record_and_receipt_pin_hashes():
    pp = _passport().output.passport
    env = _envelope(pp).output
    rec = _task("task_record", passport=pp, envelope=env).output.record
    assert rec.scope == {"tenant_id": "t", "brand_id": "b", "property_id": None, "niche_id": None, "role_id": "A14"}
    assert rec.capability_id == "C018" and rec.passport_sha256 == pp.passport_sha256
    assert rec.envelope_sha256 == env.envelope_sha256 and rec.depends_on_transcript is False
    assert rec.originating_owner == "user:editor" and rec.state == "READY_FOR_HANDOFF"
    res = _task("receipt", record=rec, passport=pp, envelope=env)
    r = res.output.receipt
    assert res.status is ResultStatus.COMPLETED and r.accepted and all(r.checks.values())
    assert r.route_back_to is None and "not a cryptographic signature" in r.seal_kind and len(r.seal) == 64
    with pytest.raises(ValueError):
        _task("receipt", passport=pp, envelope=env)  # a receipt needs the durable record


def test_receipt_rejects_stale_context_and_routes_back():
    pp = _passport().output.passport
    env = _envelope(pp).output
    rec = _task("task_record", passport=pp, envelope=env).output.record
    stale = _task("receipt", record=rec, passport=pp, envelope=env, plan={**PLAN, "context_version": "f" * 64})
    assert stale.status is ResultStatus.HELD and not stale.output.receipt.accepted
    assert stale.output.receipt.route_back_to == "user:editor"
    assert "context_current" in stale.warnings[0] and "originating owner" in stale.warnings[0]
    tampered = rec.model_copy(update={"receiver_role_id": "A15"})
    bad = _task("receipt", record=tampered, passport=pp, envelope=env)
    assert not bad.output.receipt.accepted and not bad.output.receipt.checks["record_intact"]


# ---- A48 / C035: memory feedback --------------------------------------------------------------------
def test_feedback_separates_and_never_overwrites():
    pp = _passport(memory=[_mem("k1"), _mem("h1", kind="content_history", status="pending_approval",
                                            trust="quarantined")],
                   subject={**SUBJECT, "approval_ids": ["p1", "p2", "p3"]},
                   decisions=[{"approval_id": "p1", "decision": "GO", "asset_sha256": SHA},
                              {"approval_id": "p2", "decision": "REJECTED", "asset_sha256": SHA},
                              {"approval_id": "p3", "decision": "PENDING", "asset_sha256": SHA}]).output.passport
    inp = {"stage": "feedback", "scope": {"tenant_id": "t", "brand_id": "b"}, "passport": pp.model_dump(mode="json"),
           "receipt_sha256": "9" * 64, "receipt_accepted": True}
    res = sh.memory_context(_rt("A48"), sh.MemoryInput.model_validate(inp))
    fb = res.output.feedback
    assert res.status is ResultStatus.NEEDS_REVIEW and res.output.decision == "HOLD_FOR_HUMAN_APPROVAL"
    assert fb.facts_used == ("k1",) and fb.hypotheses_labelled == ("h1",)
    assert fb.accepted_decisions == ("p1",) and fb.rejected_decisions == ("p2",) and fb.pending_decisions == ("p3",)
    assert fb.overwrites == () and fb.promotions == ()
    with pytest.raises(ValidationError):
        sh.MemoryFeedback.model_validate({**fb.model_dump(mode="json"), "overwrites": ["p1"]})
    with pytest.raises(ValueError):
        sh.memory_context(_rt("A48"), sh.MemoryInput.model_validate({**inp, "receipt_accepted": False}))


# ---- contract, planning and T03 receiver validation -------------------------------------------------
def _req(**over):
    params = {"subject_kind": "calendar_entry", "subject_id": "e1", "target_workflow_id": "W12",
              "purpose": "Draft the stop loss explainer"} | over
    return ObjectiveRequest(objective="Hand off the context of calendar_entry e1 to W12 for brand b", brand_id="b",
                            platform="context", channel_id="context", format="context",
                            context_handoff=ContextHandoffParams(**params))


def test_handoff_request_contract():
    obj = normalize(_req())
    assert obj.intent.intent is IntentKind.CONTEXT_HANDOFF
    with pytest.raises(ValidationError):
        ContextHandoffParams(subject_kind="calendar_entry", subject_id="e1", target_workflow_id="W99", purpose="x y z")
    with pytest.raises(ValidationError):
        ContextHandoffParams(subject_kind="memory", subject_id="e1", target_workflow_id="W12", purpose="x y z")
    with pytest.raises(ValidationError):  # platform 'context' is used exactly for handoff requests
        ObjectiveRequest(objective="Explain stop losses", brand_id="b", platform="context", channel_id="c")


def _ctx(items=()):
    base = (ContextItem(key="channel", status=ContextStatus.AVAILABLE, value={"channels": []}, source="c",
                        trust=Trust.SYSTEM),)
    return ExecutionContext(context_version="d" * 64, scope=Scope(tenant_id="t", brand_id="b", property_id=None),
                            actor_id="user:editor", items=base + tuple(items), missing=(), policies=())


def test_w20_plan_routes_five_steps_and_validates_receivers(reg):
    plan = Planner(reg).plan(normalize(_req()), _ctx())
    assert plan.workflow_id == "W20" and validate_plan(plan, reg).valid
    d = [(s.workflow_step_index, s.role_id, s.capability_id, s.disposition) for s in plan.steps]
    assert d == [(1, "A48", "C035", StepDisposition.EXECUTE), (2, "A46", "O46", StepDisposition.EXECUTE),
                 (3, "A03", "O03", StepDisposition.EXECUTE), (4, "A03", "O03", StepDisposition.EXECUTE),
                 (5, "A48", "C035", StepDisposition.EXECUTE)]
    assert plan.approval.level == "sandbox_review" and plan.approval.required
    # T03: a plan whose step names a role other than the registry owner never validates (unknown receiver)
    steps = list(plan.steps)
    steps[1] = steps[1].model_copy(update={"role_id": "A44"})
    bad = plan.model_copy(update={"steps": tuple(steps)})
    bad = bad.model_copy(update={"plan_sha256": plan_digest(bad)})
    errs = validate_plan(bad, reg).errors
    assert any("unknown receiver A44" in e and "A03" in e for e in errs)
    assert any("no exact mapping (A44, O46, W20)" in e for e in errs)


# ---- the five steps chained through the real input builder; finalize against fakes ------------------
def _w20_items(subject=SUBJECT, memory=None):
    return (
        ContextItem(key="handoff_request", status=ContextStatus.AVAILABLE, source="r", trust=Trust.UNTRUSTED,
                    value={"subject_kind": "calendar_entry", "subject_id": "e1", "target_workflow_id": "W12",
                           "purpose": "Draft the stop loss explainer", "due_date": None,
                           "originating_owner": "user:editor"}),
        ContextItem(key="handoff_subject", source="db", trust=Trust.SYSTEM, value=subject,
                    status=ContextStatus.AVAILABLE if subject["found"] else ContextStatus.MISSING),
        ContextItem(key="handoff_memory", status=ContextStatus.AVAILABLE, source="db", trust=Trust.TRUSTED,
                    value=memory if memory is not None else [_mem("k1"), _mem("k2")]),
        ContextItem(key="handoff_decisions", status=ContextStatus.AVAILABLE, source="db", trust=Trust.SYSTEM,
                    value=[{"approval_id": "p1", "decision": "GO", "asset_sha256": SHA}]),
        ContextItem(key="handoff_receiver", status=ContextStatus.AVAILABLE, source="registry", trust=Trust.SYSTEM,
                    value=RECEIVER),
        ContextItem(key="brand_policy", status=ContextStatus.AVAILABLE, source="db", trust=Trust.SYSTEM,
                    value={"version": 1, "policy_sha256": "c" * 64, "rules": []}),
    )


def _run_chain(reg, items):
    plan = Planner(reg).plan(normalize(_req()), _ctx(items))
    ctx = _ctx(items)
    prior: dict = {}
    for s in plan.steps:
        impl = reg.implementation(s.role_id, s.capability_id, "W20")
        inputs = hp.w20_inputs(plan, s, ctx, prior, "22222222-2222-4222-8222-222222222222")
        res = impl.handler(FakeRT(impl.tools), impl.input_model.model_validate(inputs))
        prior[s.step_id] = res.output.model_dump(mode="json")
        if res.status is ResultStatus.HELD:
            return plan, prior, res
    return plan, prior, None


class FakeConn:
    def execute(self, *a, **k):
        return None


class FakeBrain:
    def __init__(self, policy_sha="c" * 64, conflict=None):
        self.created, self.conflict = [], conflict
        brain = self

        class Policy:
            def current(self, t, b):
                return {"policy_sha256": policy_sha}

        class Handoffs:
            def create(self, t, b, *, task_id, values, actor, correlation_id):
                if brain.conflict:
                    raise HandoffConflict(brain.conflict, "this task id already exists in another scope")
                brain.created.append((str(task_id), values))
                return {"status": "PENDING_ACCEPTANCE"}, True

        class DB:
            @contextmanager
            def scoped(self, t, b=None):
                yield FakeConn()

        self.policy, self.handoffs, self.db = Policy(), Handoffs(), DB()


def test_w20_chain_and_finalize(reg, monkeypatch):
    plan, prior, held = _run_chain(reg, _w20_items())
    assert held is None
    eid = "22222222-2222-4222-8222-222222222222"
    rec = prior["s3"]["record"]
    assert rec["task_id"] == hp.task_id_for("t", "b", eid)
    assert prior["s4"]["receipt"]["accepted"] and prior["s5"]["decision"] == "HOLD_FOR_HUMAN_APPROVAL"
    row = {"execution_id": eid, "tenant_id": "t", "brand_id": "b", "correlation_id": "c", "property_id": None,
           "actor_id": "user:editor"}
    monkeypatch.setattr(hp, "_subject", lambda *a: dict(SUBJECT))
    monkeypatch.setattr(hp, "_decisions", lambda *a: [{"approval_id": "p1", "decision": "GO", "asset_sha256": SHA}])
    monkeypatch.setattr(hp, "_memory", lambda *a: [_mem("k1"), _mem("k2")])
    brain = FakeBrain()
    st, fields, detail = hp.finalize_w20(brain, row, plan, prior)
    assert st == "AWAITING_APPROVAL" and fields["result"]["kind"] == "context_handoff"
    assert fields["result"]["published"] is False and brain.created[0][0] == rec["task_id"]
    assert brain.created[0][1]["receiver_role_id"] == "A14" and detail["task_id"] == rec["task_id"]
    # tampered chain -> held, nothing recorded
    bad = {**prior, "s2": {**prior["s2"], "passport_sha256": "0" * 64}}
    assert hp.finalize_w20(FakeBrain(), row, plan, bad)[0] == "HELD"
    # stale: policy changed, a decision changed, a source was retracted -> held, routed back
    st2, f2, _ = hp.finalize_w20(FakeBrain(policy_sha="9" * 64), row, plan, prior)
    assert st2 == "HELD" and f2["failure"]["code"] == "STALE_CONTEXT" and "user:editor" in f2["failure"]["message"]
    monkeypatch.setattr(hp, "_memory", lambda *a: [_mem("k1", status="retracted"), _mem("k2")])
    assert hp.finalize_w20(FakeBrain(), row, plan, prior)[1]["failure"]["code"] == "STALE_CONTEXT"
    monkeypatch.setattr(hp, "_memory", lambda *a: [_mem("k1"), _mem("k2")])
    monkeypatch.setattr(hp, "_decisions", lambda *a: [{"approval_id": "p1", "decision": "REVOKED",
                                                       "asset_sha256": SHA}])
    assert hp.finalize_w20(FakeBrain(), row, plan, prior)[1]["failure"]["code"] == "STALE_CONTEXT"
    monkeypatch.setattr(hp, "_decisions", lambda *a: [{"approval_id": "p1", "decision": "GO", "asset_sha256": SHA}])
    # a task id that exists in another scope is never merged
    st3, f3, _ = hp.finalize_w20(FakeBrain(conflict="TASK_ID_COLLISION"), row, plan, prior)
    assert st3 == "HELD" and f3["failure"]["code"] == "TASK_ID_COLLISION"


def test_w20_missing_subject_holds_before_any_record(reg):
    _, prior, held = _run_chain(reg, _w20_items(subject={"kind": "calendar_entry", "subject_id": "e404",
                                                         "found": False}))
    assert held is not None and "R09-02" in held.warnings[0] and set(prior) == {"s1"}
