"""Batch 6 lane C: editorial format variants. A15 C020 opening hook at W12 step 2 (whatsapp) and A17 C078 glossary
brief at W11 step 1 (article). Covers the handler rules, routing by format on enabled platforms only, plan
validation, and the chain through the service's unchanged input builders (variant inputs = default inputs) up to
the independent review. Pure tests: no Postgres, Temporal, network or real provider (the mock-shaped FakeRT only).
"""

from __future__ import annotations

import hashlib
from types import SimpleNamespace

import pytest

from brain_nexus.agents.central_brain import planner as pl
from brain_nexus.agents.central_brain import skills as sk
from brain_nexus.agents.central_brain import skills_b6c_editorial as ed
from brain_nexus.agents.central_brain.contracts import (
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
from brain_nexus.agents.central_brain.service import CentralBrain
from brain_nexus.core.contracts import Scope
from brain_nexus.prompt_registry.snapshot import pinned_snapshot

OBJ = "Create educational WhatsApp content explaining basic risk management in forex trading"
KP = (sk.KnowledgePoint(item_id="k1", text="Risk management means deciding in advance how much you can lose."),
      sk.KnowledgePoint(item_id="k2", text="A stop-loss order closes a position at a pre-set level to limit a loss."),
      sk.KnowledgePoint(item_id="k3", text="Leverage increases both potential gains and potential losses."))


class FakeRT:
    def __init__(self, tools):
        self.tools, self.used, self.calls = set(tools), [], 0

    def use_tool(self, name):
        if name not in self.tools:
            raise PermissionError(name)
        self.used.append(name)

    def generate(self, prompt):
        self.calls += 1
        return SimpleNamespace(output=f"[synthetic] {prompt}", synthetic=True, units=1)


@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), sk.IMPLEMENTATIONS, sk.SANDBOX_EXECUTION_POLICY)


def _impl(reg, role, cap, wf):
    return reg.implementation(role, cap, wf)


def _wa(fmt="text"):
    return normalize(ObjectiveRequest(objective=OBJ, brand_id="b", platform="whatsapp", channel_id="c", format=fmt))


def _wctx():
    k = [{"item_id": p.item_id, "content": p.text, "source_ref": f"seed:{p.item_id}"} for p in KP]
    items = (
        ContextItem(key="channel", status=ContextStatus.AVAILABLE, value={"platform": "whatsapp"}, source="config",
                    trust=Trust.SYSTEM),
        ContextItem(key="property", status=ContextStatus.AVAILABLE, value={"risk_class": "REGULATED"}, source="db",
                    trust=Trust.SYSTEM),
        ContextItem(key="topic_knowledge", status=ContextStatus.AVAILABLE, value=k, source="db", trust=Trust.TRUSTED),
        ContextItem(key="brand_guidelines", status=ContextStatus.AVAILABLE, value=[], source="db", trust=Trust.TRUSTED),
        ContextItem(key="content_history", status=ContextStatus.AVAILABLE, value=[], source="db", trust=Trust.TRUSTED),
        ContextItem(key="execution_constraints", status=ContextStatus.AVAILABLE, value={"format_limit_chars": 1000},
                    source="config", trust=Trust.SYSTEM),
    )
    return ExecutionContext(context_version="c" * 64, scope=Scope(tenant_id="t", brand_id="b", property_id=None),
                            actor_id="a", items=items, missing=(), policies=())


def _brain(reg):
    b = object.__new__(CentralBrain)  # only the pure input builders are used (no DB, no Temporal)
    b.registry = reg
    return b


# ---- A15 C020 ---------------------------------------------------------------------------------------------
def test_c020_hook_is_a_supported_point_never_invented(reg):
    impl = _impl(reg, "A15", "C020", "W12")
    rt = FakeRT(impl.tools)
    inp = sk.DraftInput(title="Basics", topic="risk management", key_points=KP, tone=(), platform="whatsapp")
    r = impl.handler(rt, inp)
    base = sk.draft_copy(FakeRT(impl.tools), inp).output
    out = r.output
    assert r.status is ResultStatus.DRAFT and out.cta is None and out.graph_steps == base.graph_steps == 2
    hook = out.sentences[1]
    assert hook.text == KP[2].text and hook.support == ("k3",)  # shortest supported point, evidence kept
    assert out.body.startswith(f"*Basics*\n\n{KP[2].text}\n\n")
    assert base.sentences[1].text not in out.body  # the generic intro is replaced, not duplicated
    assert [s.support for s in out.sentences[2:-1]] == [("k1",), ("k2",)]  # remaining points, in order
    assert all(k.text in out.body for k in KP) and out.body.count(KP[2].text) == 1
    texts = {s.text for s in out.sentences}
    assert texts - {"Basics", out.sentences[-1].text} <= {k.text for k in KP}  # no new claim
    assert any("opening hook" in w for w in r.warnings)
    assert set(rt.used) <= impl.tools and impl.uses_provider  # mock gateway only (DRAFT)


def test_c020_routing_only_for_format_on_whatsapp(reg):
    p = Planner(reg)
    plan = p.plan(_wa(), _wctx())
    assert plan.steps[1].capability_id == "C096"  # default format unchanged
    rej = {r.capability_id: r.reason for r in plan.steps[1].routing.rejected}
    assert "lower preference than C096" in rej["C020"]
    hp = p.plan(_wa("opening_hook"), _wctx())
    assert [s.capability_id for s in hp.steps[:4]] == ["C018", "C020", "C036", "C034"]
    assert hp.steps[1].disposition is StepDisposition.EXECUTE and validate_plan(hp, reg).valid
    assert hp.steps[4].disposition is StepDisposition.BLOCKED_BY_POLICY  # publishing stays blocked
    assert pl.platform_pin("W12", 2, "youtube", "opening_hook") is None
    assert reg.declared_workflows("A15", "C020") == ("W12",)
    assert p.route("W06", 3, "A15", "whatsapp").capability_id == "C096"  # not declared for W06


def test_c020_w12_chain_and_gates(reg):
    ctx, obj = _wctx(), _wa("opening_hook")
    plan = Planner(reg).plan(obj, ctx)
    brain = _brain(reg)
    prior: dict = {}
    res = None
    for s in plan.steps[:4]:
        impl = reg.implementation(s.role_id, s.capability_id, "W12")
        inputs = brain._build_inputs(plan, s.step_id, ctx, obj, prior)
        res = impl.handler(FakeRT(impl.tools), impl.input_model.model_validate(inputs))
        prior[s.step_id] = res.output.model_dump(mode="json")
    adapt, review = prior["s3"], prior["s4"]
    assert KP[2].text in adapt["payload"] and all(adapt["checks"].values())  # C036 length/structure/disclaimer
    assert review["asset_sha256"] == hashlib.sha256(adapt["payload"].encode()).hexdigest()
    assert review["decision"] == "HOLD_FOR_HUMAN_APPROVAL" and review["requires_qualified_human"] is True
    supported = {c["statement"] for c in review["claims"] if c.get("support")}
    assert KP[2].text in " ".join(supported)  # the hook is reviewed as an evidence-linked claim
    assert res is not None and res.status is ResultStatus.NEEDS_REVIEW  # regulated: an independent human reviews
    inputs4 = brain._build_inputs(plan, "s4", ctx, obj, prior)
    assert inputs4["author_role"] == "A15" and inputs4["reviewer_role"] == "A43"  # author lookup sees the variant


def test_variant_input_substitution_is_scoped(reg):
    ctx, obj = _wctx(), _wa()
    plan = Planner(reg).plan(obj, ctx)
    brain = _brain(reg)
    a = brain._build_inputs(plan, "s1", ctx, obj, {})
    assert a["topic"] and a["platform"] == "whatsapp"  # default plans are untouched
    assert pl.VARIANT_DEFAULTS[("W12", "C020")] == "C096"
