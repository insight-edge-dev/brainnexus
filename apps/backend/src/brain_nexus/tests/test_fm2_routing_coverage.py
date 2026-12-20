"""Final mission fm-2-ai: every model-backed task kind reaches a configured route through
``provider_setup.configure_gateway`` once the owner has verified the generated config. DB-free; no network.

The owner verification is SIMULATED in memory only (AI_DOCS_READ -> OWNER_VERIFIED on a copy written to ``tmp_path``);
nothing here is a real verification, approval or spend authorization, and no adapter is ever constructed.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from brain_nexus.agents.central_brain.intelligence.evaluation import TASK_PURPOSE
from brain_nexus.agents.central_brain.intelligence.tasks import BRAIN_TASKS
from brain_nexus.agents.central_brain.production_b9c_ai import PRODUCTION_TASKS
from brain_nexus.connectors import model_routing as mr
from brain_nexus.connectors import provider_setup
from brain_nexus.connectors import staging_eval as se
from brain_nexus.connectors.provider_types import (
    Complexity,
    ContentPart,
    ErrorKind,
    Message,
    Operation,
    ProviderError,
    ProviderRequest,
)

BACKEND = Path(__file__).resolve().parents[3]


def _prep():
    spec = importlib.util.spec_from_file_location("fm2_prep", BACKEND / "scripts" / "prepare_provider_config.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def simulated_owner_verified() -> dict:
    prep = _prep()
    cfg = prep.build_config(json.loads(prep.TEMPLATE.read_text(encoding="utf-8")),
                            json.loads(prep.MODELS.read_text(encoding="utf-8")), "20261221T000000Z")
    for r in [*cfg["routes"], *cfg["purpose_routes"], *cfg["rates"]]:
        if r.get("source") == "AI_DOCS_READ":
            r["source"] = "OWNER_VERIFIED"
    return cfg


class _GW:
    def __init__(self):
        self.rates, self.factories = {}, {}
        self.route_resolver = None

    def register_adapter_factory(self, provider_id, factory, *, supported_operations=None):
        self.factories[provider_id] = (factory, supported_operations)  # never invoked here


@pytest.fixture
def resolver(tmp_path):
    p = tmp_path / "providers.json"
    p.write_text(json.dumps(simulated_owner_verified()), encoding="utf-8")
    gw = provider_setup.configure_gateway(_GW(), environ={"BN_ENV": "dev", "BN_PROVIDER_CONFIG": str(p),
                                                          "BN_PROVIDER_GATEWAY_CONFIG": str(tmp_path / "none.json")})
    assert gw.activation_required and "openai" in gw.factories and gw.route_resolver is not None
    return gw.route_resolver


def _req(op: Operation, cx: Complexity, **kw) -> ProviderRequest:
    base = dict(idempotency_key="idem-route-0001", correlation_id="c", tenant_id="t", brand_id="b",
                provider_id="openai", operation=op, complexity=cx,
                messages=(Message(role="user", trusted=True, parts=(ContentPart(kind="text", text="x"),)),))
    base.update(kw)
    return ProviderRequest(**base)


def test_generated_config_is_never_routable_before_owner_verification(tmp_path):
    prep = _prep()
    cfg = prep.build_config(json.loads(prep.TEMPLATE.read_text(encoding="utf-8")),
                            json.loads(prep.MODELS.read_text(encoding="utf-8")), "20261221T000000Z")
    p = tmp_path / "providers.json"
    p.write_text(json.dumps(cfg), encoding="utf-8")
    gw = provider_setup.configure_gateway(_GW(), environ={"BN_ENV": "dev", "BN_PROVIDER_CONFIG": str(p),
                                                          "BN_PROVIDER_GATEWAY_CONFIG": str(tmp_path / "x.json")})
    for spec in BRAIN_TASKS.values():
        with pytest.raises(ProviderError) as e:
            gw.route_resolver(_req(spec.operation, spec.complexity))
        assert e.value.kind is ErrorKind.NOT_AUTHORIZED


@pytest.mark.parametrize("kind", sorted(BRAIN_TASKS))
def test_every_brain_task_routes_generically_and_by_purpose(resolver, kind):
    spec = BRAIN_TASKS[kind]
    generic = resolver(_req(spec.operation, spec.complexity))
    assert generic.model_id in ("gpt-6-luna", "gpt-6.2-sol")
    tagged = resolver(_req(spec.operation, spec.complexity, options={mr.PURPOSE_OPTION: TASK_PURPOSE[kind]}))
    assert tagged.model_id in ("gpt-6-luna", "gpt-6.2-sol") and mr.PURPOSE_OPTION not in tagged.options


def test_production_run_tasks_route(resolver):
    for spec in PRODUCTION_TASKS.values():
        r = resolver(_req(spec.operation, spec.complexity, options={mr.PURPOSE_OPTION: TASK_PURPOSE[spec.task_kind]}))
        assert r.model_id


@pytest.mark.parametrize("op", [Operation.TEXT, Operation.STRUCTURED, Operation.REASONING, Operation.EMBEDDING,
                                Operation.SPEECH])
@pytest.mark.parametrize("cx", list(Complexity))
def test_every_operation_and_complexity_routes(resolver, op, cx):
    kw = {"messages": (), "input_texts": ("hello",)} if op in (Operation.EMBEDDING, Operation.SPEECH) else {}
    r = resolver(_req(op, cx, **kw))
    expect = {Operation.EMBEDDING: "text-embedding-3-small", Operation.SPEECH: "gpt-realtime-2.1-mini"}
    assert r.model_id == expect.get(op, r.model_id) and r.model_id


def test_purpose_specific_model_differs_from_the_generic_route(resolver):
    """Claims/compliance go to the reasoning-grade model only when the request carries its purpose."""
    spec = BRAIN_TASKS["brain_financial_claims"]
    assert resolver(_req(spec.operation, spec.complexity,
                         options={mr.PURPOSE_OPTION: "financial_claim_extraction"})).model_id == "gpt-6.2-sol"


def test_smoke_requests_route(resolver):
    for r in se.smoke_requests("t", "run1"):
        assert resolver(r.model_copy(update={"brand_id": "b"})).model_id == "gpt-6-luna"


def test_media_image_requests_are_refused_until_ceilings_and_tagging_exist(resolver):
    from brain_nexus.media.provider_tasks import ImageTask, prepare_image

    task = ImageTask.model_validate({k: v for k, v in {
        "task_id": "img1", "brief": "a calm chart", "width": 1024, "height": 1024, "n": 1,
        "purpose": "thumbnail"}.items() if k in ImageTask.model_fields})
    prepared = prepare_image(task, tenant_id="t", brand_id="b", correlation_id="c", provider_id="openai")
    with pytest.raises(ProviderError) as e:
        resolver(prepared.request)
    # media/provider_tasks.py puts its own media purpose under the routing key "purpose" (not a routing purpose)
    assert e.value.kind is ErrorKind.INVALID_REQUEST and "purpose" in e.value.message
    # tagged correctly, an image request is still refused: no OWNER_VERIFIED per-image ceiling exists
    tagged = prepared.request.model_copy(update={"options": {"size": "1024x1024", "quality": "low", "n": 1,
                                                             mr.PURPOSE_OPTION: "image_generation"}})
    with pytest.raises(ProviderError) as e:
        resolver(tagged)
    assert e.value.kind in (ErrorKind.NOT_AUTHORIZED, ErrorKind.UNSUPPORTED)


def test_media_voiceover_routes_to_the_realtime_model(resolver):
    from brain_nexus.media.provider_tasks import VoiceTask, prepare_voiceover

    prepared = prepare_voiceover(VoiceTask(task_id="v1", script="Hello.", voice_id="marin"), tenant_id="t",
                                 brand_id="b", correlation_id="c", provider_id="openai",
                                 approved_voices=frozenset({"marin"}))
    assert resolver(prepared.request).model_id == "gpt-realtime-2.1-mini"


def test_ai_operator_is_never_recorded_as_human():
    spec = importlib.util.spec_from_file_location("fm2_smoke", BACKEND / "scripts" / "provider_smoke.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.operator_is_human("op-jane", {}) is True
    assert mod.operator_is_human("ai-operator", {}) is False
    assert mod.operator_is_human("AI-Operator", {}) is False
    assert mod.operator_is_human("op-jane", {"CLAUDECODE": "1"}) is False
