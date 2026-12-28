"""Mission 45: which AI services the platform uses is not for the people of a client (no database)."""

from __future__ import annotations

import copy
import re
from types import SimpleNamespace

import pytest

from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import READER_ROLE
from brain_nexus.core.clients import is_client_person, operator_tenant, sees_supplier_costs
from brain_nexus.core.content_items import ContentCenter, ContentError, _costs_visible
from brain_nexus.core.contracts import Scope
from brain_nexus.core.work_map import WorkMap
from brain_nexus.media.benchmark.runner import KIND
from brain_nexus.sandbox import watchdog_router
from brain_nexus.sandbox.benchmark_router import build_benchmark_router, without_prices
from brain_nexus.sandbox.content_router import portal_view
from brain_nexus.sandbox.generation_router import without_costs
from brain_nexus.sandbox.providers_router import build_providers_router
from brain_nexus.sandbox.service import SandboxError, SandboxService
from brain_nexus.workflows.automation.store import for_reader
from brain_nexus.workflows.executions import _sees_costs


def person(tenant: str, session: str | None = "s", *roles: str) -> Principal:
    return Principal("somebody", frozenset(roles or ("tenant_admin",)), Scope(tenant_id=tenant, brand_id=None, property_id=None), human=True, session_id=session)


class Gateway:
    asked: list[str] = []

    def health_report(self, tenant: str) -> list:
        self.asked.append(tenant)
        return []

    def real_execution_enabled(self) -> bool:
        return False


class Service:
    def __init__(self, p: Principal):
        self.p = p

    def principal(self, _authorization, *, client_ok: bool = False):
        return self.p


def routes(p: Principal) -> dict:
    return {r.path: r.endpoint for r in build_providers_router(Service(p), gateway=Gateway).routes}


@pytest.mark.parametrize("path", ["/sandbox/v1/providers", "/sandbox/v1/providers/elevenlabs/readiness"])
@pytest.mark.parametrize("role", ["tenant_admin", "publisher", "sandbox_approver"])
def test_nobody_signed_in_for_a_client_reads_the_services(path, role):
    Gateway.asked.clear()
    with pytest.raises(SandboxError) as e:
        routes(person("client-a", "s", role))[path](authorization=None)
    assert (e.value.status, e.value.error_code) == (403, "PLATFORM_ONLY")
    assert Gateway.asked == []  # refused before anything is read


def test_nobody_of_the_platform_but_an_administrator_reads_them():
    with pytest.raises(SandboxError) as e:
        routes(person(operator_tenant(), "s", "operator"))["/sandbox/v1/providers"](authorization=None)
    assert (e.value.status, e.value.error_code) == (403, "PLATFORM_ONLY")


@pytest.mark.parametrize("role", ["tenant_admin", "billing_approver", "account_owner", "publisher"])
def test_nobody_signed_in_for_a_client_sees_what_the_suppliers_cost(role):
    mine, ours = person("client-a", "s", role), person(operator_tenant(), "s", "platform_admin")
    for may in (sees_supplier_costs, _costs_visible, _sees_costs, WorkMap._sees_costs):  # the content page, a run, the map: one rule
        assert may(mine) is False and may(ours) is True
    order = {"kind": "picture", "status": "completed", "reserved_microcredits": 5, "cost_microcredits": 4}
    seen = without_costs({"items": [order], "by_provider": [{"provider_id": "openai", "cost_microcredits": 4}], "cost_microcredits": 4, "unsettled": 0, "note": "n"})
    assert seen == {"items": [{**order, "reserved_microcredits": None, "cost_microcredits": None}], "by_provider": [], "cost_microcredits": None, "unsettled": 0, "note": "n"}
    assert "costs.supplier" not in portal_view(mine)["permissions"] and "costs.supplier" in portal_view(ours)["permissions"]


@pytest.mark.parametrize("role", ["tenant_admin", "publisher", "sandbox_approver"])
def test_nobody_signed_in_for_a_client_reads_the_state_of_the_servers(role, monkeypatch):
    monkeypatch.setattr(watchdog_router, "read_watchdog_state", lambda _path: {"status": "MISSING"})

    def state(p: Principal):
        return next(r.endpoint for r in watchdog_router.build_watchdog_router(Service(p)).routes)(authorization=None)

    with pytest.raises(SandboxError) as e:
        state(person("client-a", "s", role))
    assert (e.value.status, e.value.error_code) == (403, "PLATFORM_ONLY")
    assert state(person(operator_tenant(), "s", "platform_admin")) == {"status": "MISSING"}
    with pytest.raises(SandboxError):  # nor a development token of a client: no tool needs it
        state(person("client-a", None))


@pytest.mark.parametrize("role", ["tenant_admin", "publisher", "brand_editor", "sandbox_approver"])
def test_nobody_signed_in_for_a_client_reads_what_a_service_costs(role):
    def plan(p: Principal, gateway=lambda: pytest.fail("read before the refusal")):
        found = {r.path: r.endpoint for r in build_benchmark_router(Service(p), gateway=gateway).routes}
        return found["/sandbox/v1/benchmark/plan"](stage="full", mode="live", brand_id=None, authorization=None)

    with pytest.raises(SandboxError) as e:
        plan(person("client-a", "s", role))
    assert (e.value.status, e.value.error_code) == (403, "PLATFORM_ONLY")


def test_a_client_reads_its_own_test_run_without_our_prices():
    run = {"run_id": "r", "plan": {"stage": "full", "costs": {"lines": [{"max_microcredits": 5}], "stage_maximum": "USD 5"}},
           "samples": [{"sample_id": "S1", "status": "PRODUCED", "max_usd": "5", "cost": {"cost_microcredits": 5}}],
           "failure": {"code": "CAP_EXCEEDED", "message": "needs USD 5 more", "budget": {"left": 5}, "network_calls": 0},
           "items": [{"item_id": "D01", "ledger": [{"x": 5}], "reconciled_cost": 5, "usage": {"seconds": 8}, "verdict": "PASS"}]}
    assert without_prices(run) == {
        "run_id": "r", "plan": {"stage": "full"}, "samples": [{"sample_id": "S1", "status": "PRODUCED"}],
        "failure": {"code": "CAP_EXCEEDED", "message": "not shown here", "network_calls": 0},
        "items": [{"item_id": "D01", "usage": {"seconds": 8}, "verdict": "PASS"}]}


@pytest.mark.parametrize("role", ["tenant_admin", "publisher", "brand_editor"])
def test_a_paid_test_run_tells_a_client_no_price_and_no_service_as_a_stored_run_either(role):
    row = {"spec_workflow_id": None, "objective": {"kind": KIND, "stage": "full", "request": {"confirm_spend": True, "max_microcredits": 5}},
           "plan": {"costs": {"lines": [{"provider_id": "openai", "max_usd": "5"}]}, "preflight": {"limits": {"openai": {"max_microcredits": 5}}},
                    "providers": {"narration": "elevenlabs"}, "media_store": "cloudinary", "made_before": 2},
           "steps": [{"verdict": "PASS", "max_microcredits": 5, "orders": [{"provider_id": "openai", "model_id": "gpt-x", "status": "READY"}]},
                     {"op": "elevenlabs", "title": "Our video about OpenAI", "route": {"engine": "elevenlabs", "reasons": ["the selected narrator is elevenlabs"]},
                      "message": "artwork u01 (openai): FAILED"}],
           "result": {"halted": None, "spent_microcredits": 5, "calls_by_provider": {"heygen": 1}}}
    own = {**row, "objective": {"kind": "content", "max_microcredits": 6}}  # the limit a client gave its own piece stays
    held = {"paid": row, "own": own}
    svc = SandboxService.__new__(SandboxService)
    svc._brain = SimpleNamespace(view=lambda r, include_events=True: copy.deepcopy(r), store=SimpleNamespace(
        get=lambda _t, _b, e: held[e], list=lambda _t, _b: list(held.values())))
    mine, ours = person("client-a", "s", role), person(operator_tenant(), "s", "platform_admin")
    paid, (first, second) = svc.brain_get(mine, "paid"), svc.brain_list(mine)
    assert paid["objective"] == {"kind": KIND, "stage": "full", "request": {"confirm_spend": True}} and paid["plan"] == {"media_store": "media storage", "made_before": 2}
    assert paid["steps"] == [
        {"verdict": "PASS", "orders": [{"provider_id": "text and picture service", "status": "READY"}]},
        {"op": "voice service", "title": "Our video about OpenAI", "message": "artwork u01 (text and picture service): FAILED",  # a title is what somebody wrote
         "route": {"engine": "voice service", "reasons": ["the selected narrator is voice service"]}}] and paid["result"] == {"halted": None}
    assert first["objective"] == paid["objective"] and second["objective"] == own["objective"] and svc.brain_get(mine, "own") == own
    assert svc.brain_get(ours, "paid") == row and svc.brain_list(ours)[0]["objective"] == row["objective"]


@pytest.mark.parametrize("role", ["tenant_admin", "publisher", "brand_editor"])
def test_a_paid_test_run_and_its_evidence_name_no_service_to_a_client(role, monkeypatch):
    from contextlib import nullcontext

    from brain_nexus.core.service_names import NAMES
    from brain_nexus.media.benchmark import evidence as ev
    from brain_nexus.sandbox import benchmark_router as br

    at = "2026-12-28T01:00:00.000Z"
    run = {"label": "l", "run_id": "r", "tenant_id": "client-a", "brand_id": "b", "property_id": None, "stage": "smoke", "mode": "live", "status": "HELD",
           "definition_sha256": None, "definition_version": None, "requested_by": "x", "synthetic": False, "failure": None, "created_at": at, "updated_at": at,
           "plan": {"providers": {"text": "openai"}, "media_store": "cloudinary", "preflight": {"limits": {"heygen": {"max_microcredits": 5}}}, "made_before": 2},
           "samples": [{"sample_id": "S1", "op": "elevenlabs", "provider_id": "elevenlabs", "route": {"engine": "elevenlabs", "provider_id": "elevenlabs"}}],
           "deliverables": [{"deliverable_id": "D", "title": "Our video about OpenAI", "message": "artwork u01 (openai): FAILED", "orders": [{"provider_id": "openai"}]}],
           "result": {"calls_by_provider": {"heygen": 1}, "halted": None}}
    proof = {"label": "l", "run_id": "r", "stage": "smoke", "mode": "live", "status": "HELD", "not_reported": "not reported", "synthetic": False,
             "items": [{"item_id": "S1", "op": "elevenlabs", "provider": {"provider_id": "elevenlabs", "model_id": "m"}, "reconciled_cost": 5,
                        "cloudinary_asset_id": {"provider": "cloudinary", "public_id": "p"}},
                       {"item_id": "D", "cloudinary_asset_id": "not reported: stored on the local media store (Cloudinary not selected)"}]}
    monkeypatch.setattr(br, "BenchmarkRunner", lambda *_a, **_k: SimpleNamespace(get=lambda _p, _r: copy.deepcopy(run)))
    monkeypatch.setattr(ev, "build", lambda *_a: copy.deepcopy(proof))
    monkeypatch.setattr(br.media_status, "of", lambda *_a, **_k: {})

    def ask(p: Principal, tail: str = "") -> dict:
        svc = Service(p)
        svc.db = SimpleNamespace(scoped=lambda *_a: nullcontext(None))
        found = {r.path: r.endpoint for r in build_benchmark_router(svc, gateway=Gateway).routes if "GET" in r.methods}
        return found["/sandbox/v1/benchmark/runs/{run_id}" + tail](request=SimpleNamespace(app=None, headers={}), run_id="r", authorization=None)

    mine, ours = person("client-a", "s", role), person(operator_tenant(), "s", "platform_admin")
    seen, shown = ask(mine), ask(mine, "/evidence")
    assert seen["deliverables"][0].pop("title") == "Our video about OpenAI"  # what somebody wrote stays
    assert not NAMES.search(str(seen)) and not NAMES.search(str(shown)) and "microcredits" not in str(seen)
    assert seen["plan"] == {"media_store": "media storage", "made_before": 2} and seen["samples"][0]["op"] == "voice service"
    assert seen["deliverables"][0]["message"] == "artwork u01 (text and picture service): FAILED" and seen["result"] == {"halted": None}
    assert shown["items"][0] == {"item_id": "S1", "op": "voice service", "provider": {"provider_id": "voice service"},
                                 "stored_asset_id": {"provider": "media storage", "public_id": "p"}}
    full = ask(ours)
    assert {k: full[k] for k in ("plan", "samples", "deliverables", "result")} == {k: run[k] for k in ("plan", "samples", "deliverables", "result")}
    assert ask(ours, "/evidence") == proof


@pytest.mark.parametrize("role", ["tenant_admin", "publisher", "brand_editor"])
def test_the_list_of_pieces_names_no_engine_to_a_client(role):
    mine, ours = person("client-a", "s", role), person(operator_tenant(), "s", "platform_admin")
    rows = [{"brand_id": None, "production_run_id": None}]
    ContentCenter._mark_providers(None, mine, "client-a", rows)
    assert rows[0]["providers"] is None
    ContentCenter._mark_providers(None, ours, "client-a", rows)
    assert rows[0]["providers"] == []
    with pytest.raises(ContentError) as e:
        ContentCenter._filters(mine, None, provider="openai")
    assert (e.value.status, e.value.code) == (403, "SCOPE_DENIED") and ContentCenter._filters(ours, None, provider="openai")["provider"] == "openai"


def test_an_administrator_and_a_development_token_still_read_them():
    for p in (person(operator_tenant(), "s", "platform_admin"), person("client-a", None)):
        assert routes(p)["/sandbox/v1/providers"](authorization=None)["real_execution"] == "DISABLED"
    assert is_client_person(person("client-a")) and not is_client_person(person("client-a", None))
    assert not is_client_person(person(operator_tenant()))


def studio(p: Principal, monkeypatch, said: dict | None = None) -> dict:
    """The studio's routes for this person, with a settled proposal and a settled estimate behind them."""
    from brain_nexus.sandbox import studio_router as sr

    class Db:
        def scoped(self, *_a, **_kw):
            from contextlib import nullcontext

            return nullcontext(None)

    s = Service(p)
    s.db, s.settings = Db(), None
    monkeypatch.setattr(sr.se, "verified_rates", lambda *_a: {})
    monkeypatch.setattr(sr.sm, "stored", lambda _conn: {})
    monkeypatch.setattr(sr.pa, "load", lambda: None)
    monkeypatch.setattr(sr.pa, "problems", lambda *_a: [])
    monkeypatch.setattr(sr.sc, "balance", lambda *_a: None)
    monkeypatch.setattr(sr.sc, "voice_rate", lambda *_a: None)
    monkeypatch.setattr(sr.pp, "resolve_safe", lambda *_a, **_kw: (sr.pp.ProviderPipeline(narration="elevenlabs", presenter="heygen"), None))
    kept = {"selection_id": "s", "result": said}
    monkeypatch.setattr(sr.Studio, "propose", lambda *_a, **_kw: said)
    monkeypatch.setattr(sr.Studio, "store", lambda *_a, **_kw: kept)
    monkeypatch.setattr(sr.Studio, "override", lambda *_a, **_kw: kept)
    monkeypatch.setattr(sr.Studio, "history", lambda *_a, **_kw: {"tenant_id": "client-a", "total": 1, "items": [kept]})
    return {(m, r.path.removeprefix("/sandbox/v1/studio")): r.endpoint for r in sr.build_studio_router(s, reader=object()).routes for m in r.methods}


ANSWER = {
    "tenant_id": "client-a", "brand_id": "one", "narration": "elevenlabs", "speech_model": None, "passed_over": [], "candidates": {"voice": [], "avatar": []},
    "avatar": {"provider_id": "heygen", "person_id": "look", "name": "Anna", "engines": ["avatar_3"], "reasons": ["the settings name this presenter"], "needed_for_real": []}, "voice": None,
    "engine": {"engine": "avatar_3", "provider_id": "heygen", "reasons": ["economy quality: the cheaper presenter first"],
               "passed_over": [{"engine": "avatar_6", "reason": "costs up to 4321 microcredits, 100 are left"}]},
    "model": {"model_id": "eleven_v3", "automatic": True, "reasons": ["Eleven v3: fast, at half the price"], "passed_over": [{"model_id": "eleven_v4", "reason": "needs 987 credits, 654 are left"}]},
    "notes": ["No ElevenLabs voice can be used for real generation now, so OpenAI's voice narrates."],
    "needed_for_real": [{"code": "PAID_PLAN_REQUIRED", "message": "Needs a paid plan of ElevenLabs"}]}
PRICE_WORDS = ("4321", "987", "654", "cheap", "price", "microcredits,", "USD")


@pytest.mark.parametrize("role", ["tenant_admin", "brand_editor"])
@pytest.mark.parametrize("path", ["/engines", "/speech-models"])
def test_the_engines_of_the_studio_and_their_prices_are_the_platforms(path, role, monkeypatch):
    with pytest.raises(SandboxError) as e:
        studio(person("client-a", "s", role), monkeypatch)[("GET", path)](authorization=None)
    assert (e.value.status, e.value.error_code) == (403, "PLATFORM_ONLY")
    assert "heygen" not in e.value.message.lower() and "elevenlabs" not in e.value.message.lower()
    for ours in (person(operator_tenant(), "s", "platform_admin"), person("client-a", None, READER_ROLE)):  # also while looking at one client (``client_read.narrow``)
        items = studio(ours, monkeypatch)[("GET", path)](authorization=None)["items"]
        assert items and all(x["price"]["status"] and x["price"]["source"] for x in items)


@pytest.mark.parametrize("role", ["tenant_admin", "brand_editor"])
def test_a_choice_and_an_estimate_tell_a_client_no_price_of_a_supplier(role, monkeypatch):
    from brain_nexus.sandbox.studio_router import StudioAsk, StudioEstimate, StudioEstimateBody, StudioOverride

    ask, change = StudioAsk(brand_id="one", content_format="youtube_short"), StudioOverride(presenter_engine="avatar_3", reason="a test")
    body = StudioEstimateBody(brand_id="one", content_format="youtube_short", seconds=30, characters=400, pictures=3)

    def answers(p: Principal) -> tuple[list, dict]:
        r = studio(p, monkeypatch, ANSWER)
        plans = [r[("POST", "/recommend")](ask, None, None), r[("POST", "/selections")](ask, None, None)["result"],
                 r[("GET", "/selections")](None, None, None, 50, 0, None)["items"][0]["result"], r[("POST", "/selections/{selection_id}/override")]("s", change, None, None, None)["result"]]
        return plans, r[("POST", "/estimate")](body, None, None)

    plans, cost = answers(person("client-a", "s", role))
    for plan in plans:
        words = str(plan)
        assert not [w for w in PRICE_WORDS if w in words] and plan["engine"]["provider_id"] is None
        assert (plan["engine"]["engine"], plan["engine"]["passed_over"][0]["reason"]) == ("avatar_3", "is over the limit given for this piece")
        assert plan["model"]["model_id"] == "eleven_v3" and plan["model"]["reasons"] == ["voice model v3: fast"]
        assert plan["avatar"] == ANSWER["avatar"]  # who presents, and why, stays
        assert "ElevenLabs" not in str((plan["notes"], plan["needed_for_real"], plan["engine"])) and "OpenAI" not in str(plan["notes"])
    StudioEstimate.model_validate(cost)
    assert cost["amounts_visible"] is False and [x["label"] for x in cost["lines"]] and any(x["units"] == 400 for x in cost["lines"])
    whole = ("expected_microcredits", "highest_microcredits", "expected_usd", "highest_usd", "complete")
    assert [cost[k] for k in whole] == [None] * 5  # an administrator and an editor do not decide about this money
    asked = answers(person("client-a", "s", role, "billing_approver"))[1]
    StudioEstimate.model_validate(asked)
    assert asked["highest_microcredits"] > 0 and asked["highest_usd"] and {**asked, **dict.fromkeys(whole)} == cost  # the whole amount, and nothing else
    for x in cost["lines"]:
        assert (x["price"], x["provider_id"], x["expected_microcredits"], x["highest_microcredits"]) == (None, None, None, None)
    assert cost["credits"] is None and "elevenlabs" not in str(cost).lower() and "heygen" not in str(cost).lower()

    plans, cost = answers(person(operator_tenant(), "s", "platform_admin"))
    assert all(p == ANSWER for p in plans)  # the platform reads everything as it is
    StudioEstimate.model_validate(cost)
    assert cost["highest_microcredits"] > 0 and cost["highest_usd"] and all(x["price"]["source"] for x in cost["lines"]) and cost["credits"]


@pytest.mark.parametrize("role", ["tenant_admin", "brand_editor", "publisher", "sandbox_approver"])
def test_a_run_tells_a_client_the_most_it_may_use_and_not_what_the_suppliers_took(role):
    run = {"run_id": "r", "estimated_cost_microcredits": 900, "actual_cost_microcredits": 321, "detail": {"result": {"published": False, "actual_cost_microcredits": 321, "orders": [{"cost_microcredits": 321}]}}}
    mine = for_reader(person("client-a", "s", role), run)
    assert "321" not in str(mine) and (mine["estimated_cost_microcredits"], mine["actual_cost_microcredits"]) == (900, None)
    assert mine["detail"]["result"] == {"published": False, "orders": [{}]}
    assert for_reader(person(operator_tenant(), "s", "platform_admin"), run) == run


@pytest.mark.parametrize("role", ["tenant_admin", "brand_editor", "sandbox_approver"])
def test_the_records_of_our_own_orders_are_not_read_by_a_client(role):
    """The accounts of the suppliers and the tests of our models: refused before anything is read."""
    from brain_nexus.sandbox.router import build_router
    from brain_nexus.sandbox.staging_eval_router import StagingEvalRunCreate, build_staging_eval_router

    s = Service(person("client-a", "s", role))
    s.spend = lambda p: {"providers": [p.actor_id]}
    staging = {(m, r.path.removeprefix("/sandbox/v1/staging-eval")): r.endpoint for r in build_staging_eval_router(s).routes for m in r.methods}
    spend = next(r.endpoint for r in build_router(s).routes if r.path == "/sandbox/v1/spend")
    asked = [lambda: spend(authorization=None), *(lambda k=k, a=a: staging[k](*a, authorization=None) for k, a in (
        (("GET", "/readiness"), ()), (("GET", "/smoke-plan"), ()), (("GET", "/evaluations"), (50,)), (("GET", "/evaluations/{report_id}"), ("r",)), (("GET", "/usage"), (30,)),
        (("POST", "/evaluations"), (StagingEvalRunCreate.model_construct(mode="mock"), None))))]
    for ask in asked:
        with pytest.raises(SandboxError) as e:
            ask()
        assert (e.value.status, e.value.error_code) == (403, "PLATFORM_ONLY")
    for ours in (person(operator_tenant(), "s", "platform_admin"), person("client-a", None, "brand_editor")):  # a tool with a development token too
        s.p = ours
        assert spend(authorization=None) == {"providers": ["somebody"]}


def test_what_the_engines_delivered_keeps_the_percent_and_loses_the_amounts():
    from brain_nexus.sandbox.work_registry_router import without_charges

    line = {"provider_id": "a", "model_id": "maker-v1", "orders": 3, "charged_microcredits": 77, "charged_per_order_microcredits": 77}
    option = {"id": "x", "saving_pct": 40, "charged_before_microcredits": 77, "charged_after_microcredits": 77}
    said = without_charges({"lines": [line, {**line, "model_id": "maker-v2"}, line, {**line, "model_id": None}, {**line, "provider_id": "b"}], "options": [option], "enough": 10})
    assert [x["model_id"] for x in said["lines"]] == ["Model 1", "Model 2", "Model 1", None, "Model 1"] and "maker" not in str(said)  # the model's name says who makes it
    assert "77" not in str(said) and said["options"][0]["saving_pct"] == 40 and said["lines"][0]["orders"] == 3
    assert sees_supplier_costs(person("client-a", None, READER_ROLE))  # a platform administrator who looks at one client keeps them
    assert not any(sees_supplier_costs(person("client-a", "s", r)) for r in ("tenant_admin", "publisher", "brand_editor", "billing_approver"))


def test_a_run_and_a_preparation_tell_a_client_the_sum_they_confirm_and_no_amount_of_a_supplier():
    """The answers of a run (``/production/runs``, ``/client-spending/runs``), its presenter part and the search by meaning."""
    from brain_nexus.agents.central_brain.production_b9c import ProductionActivityBudget, ProductionCostEstimate
    from brain_nexus.agents.central_brain.production_b9c_router import told
    from brain_nexus.core.supplier_costs import without_amounts
    from brain_nexus.sandbox.category_router import SemanticStateOut

    count = {"provider_requests": 2, "mock_requests": 0, "real_requests": 2}
    view = {"activity": {"budget": {**count, "mock_reserved_units": 0, "mock_used_units": 0, "real_spent_microcredits": 7712, "run_ceiling_microcredits": 500}},
            "cost_estimate": {**count, "reserved_units": 1, "estimated_upper_bound_units": 1, "estimated_upper_bound_microcredits": 7712, "real_spent_microcredits": 7712,
                              "real_rate_status": "X", "per_stage": [{"stage_key": "a", "real_spent_microcredits": 7712}]},
            "stages": [{"provenance": {"requests": [{"cost_microcredits": 7712, "synthetic": False}]}, "reason": "2 reservation(s), 7712 microcredits active"}],
            "ceiling": {"run_ceiling_microcredits": 500, "requested_microcredits": 7712}, "reservations": [{"index": 0, "cost_bound_microcredits": 7712}]}
    for role in ("tenant_admin", "brand_editor", "publisher"):
        mine = told(person("client-a", "s", role), view)
        assert "7712" not in str(mine) and mine["activity"]["budget"]["run_ceiling_microcredits"] == 500 and mine["stages"][0]["reason"] == "2 reservation(s), an amount active"
        ProductionActivityBudget.model_validate(mine["activity"]["budget"])
        ProductionCostEstimate.model_validate(mine["cost_estimate"])
    for ours in (person(operator_tenant(), "s", "platform_admin"), person("client-a", None, READER_ROLE)):
        assert told(ours, view) is view
    job = {"job_id": "j", "levels": ["brand"], "space_id": "s", "status": "DONE", "attempts": 1, "passages": 1, "done": 1, "reused": 0, "batches": 1, "spent_microcredits": 7712,
           "estimated_microcredits": 500, "started_by": "x"}
    state = without_amounts({"mode": "words", "passages_ready": 1, "passages_missing": 0, "items_left_out": 0, "may_start": True, "estimated_microcredits": 500, "job": job})
    said = SemanticStateOut.model_validate(state)
    assert said.job is not None and (said.estimated_microcredits, said.job.spent_microcredits) == (500, None)


def test_the_budget_of_the_tests_is_the_limit_of_this_client_and_what_is_left_of_it():
    from brain_nexus.sandbox.generation_router import own_limit
    from brain_nexus.sandbox.provider_selection_router import TestModeOut

    def part(name: str, *, given: bool) -> dict:
        return {"provider_id": name, "ready": given, "reasons": [], "limit_microcredits": 500, "spent_microcredits": 7712, "reserved_microcredits": 0,
                "remaining_microcredits": 300, "per_run_microcredits": 90 if given else None, "requests_used": 1}

    state = {"mode": "development", "ready": True, "available_here": True, "closed_because": None, "providers": [part("openai", given=True), part("heygen", given=False)],
             "total_limit_microcredits": 7712000, "total_spent_microcredits": 7712, "total_reserved_microcredits": 7712, "total_remaining_microcredits": 7712000,
             "stopped": {"code": "X", "reason": "r", "provider_id": "openai", "detail": "", "stopped_at": "2026-12-28T00:00:00.000Z"}, "label": "l",
             "rate_verification": "v", "read_at": "2026-12-28T00:00:00.000Z"}
    for role in ("tenant_admin", "brand_editor", "publisher"):
        mine = own_limit(person("client-a", "s", role), state)
        assert "7712" not in str(mine) and mine["providers"] == [] and "openai" not in str(mine)
        assert (mine["total_limit_microcredits"], mine["total_remaining_microcredits"], mine["total_spent_microcredits"]) == (500, 300, None)
        TestModeOut.model_validate(mine)
        nothing = own_limit(person("client-a", "s", role), {**state, "providers": [part("openai", given=False)]})
        assert nothing["total_limit_microcredits"] is nothing["total_remaining_microcredits"] is None  # nobody allowed anything
    for ours in (person(operator_tenant(), "s", "platform_admin"), person("client-a", None, READER_ROLE)):
        assert own_limit(ours, state) is state


def test_an_order_of_media_tells_a_client_the_whole_amount_only():
    from brain_nexus.sandbox.generation_router import one_sum

    line = {"need_id": "n", "provider_id": "openai", "max_microcredits": 7712, "prepared": True, "reason": "", "route": {"reasons": ["costs up to 7712 microcredits, 3 are left"]}}
    gone = {**line, "reason": "BUDGET: up to 7712 microcredits, 7712 left for this piece"}
    plan = {"max_microcredits": 900, "requests": [line], "dropped": [gone]}
    for role in ("brand_editor", "publisher", "tenant_admin"):
        mine = one_sum(person("client-a", "s", role), plan)
        assert "7712" not in str(mine) and "microcredits," not in str(mine) and mine["max_microcredits"] == 900
        assert mine["dropped"][0]["reason"] == "BUDGET: over the limit given for this piece"
        assert "7712" not in str(one_sum(person("client-a", "s", role), {"max_microcredits": 900, "items": [gone]}))
    assert one_sum(person(operator_tenant(), "s", "platform_admin"), plan) is plan


def test_a_presenter_part_tells_a_client_no_amount_of_the_supplier():
    from brain_nexus.media.presenter_models import PresenterEstimate
    from brain_nexus.sandbox.media_router import presenter_sum

    limits = dict.fromkeys(("per_request_max_microcredits", "per_run_max_microcredits", "daily_max_microcredits", "max_microcredits"), 7712)
    said = {"provider_id": "heygen", "clips": [{"index": 0, "chars": 9, "bound_seconds": 30, "cost_bound_microcredits": 7712}], "chunk_limit_chars": 100,
            "per_clip_max_microcredits": 7712, "per_video_microcredits": 7712, "rate_source": "price list 7712", "cost_note": "7712 a second", "usd_per_video_bound": 0.7712,
            "spend_limits": {"state": "APPROVED", **limits}, "within_limits": True, "blockers": [], "synthetic": False}
    for role in ("brand_editor", "publisher", "tenant_admin"):
        mine = presenter_sum(person("client-a", "s", role), said)
        PresenterEstimate.model_validate(mine)
        assert "7712" not in str(mine) and "heygen" not in str(mine).lower() and mine["per_video_microcredits"] is mine["usd_per_video_bound"] is mine["rate_source"] is None
        order = presenter_sum(person("client-a", "s", role), {"cost_bound_microcredits": 7712, "rate_source": "7712", "cost_note": "7712", "cost_estimate": {"per_clip_microcredits": 7712},
                                                              "job": {"cost_bound_microcredits": 7712}})
        assert "7712" not in str(order) and order["cost_bound_microcredits"] is None
        assert presenter_sum(person("client-a", "s", role), {"items": [{"cost_bound_microcredits": 7712}]}) == {"items": [{"cost_bound_microcredits": None}]}
    assert presenter_sum(person(operator_tenant(), "s", "platform_admin"), said) == said
    assert "7712" in str(presenter_sum(person("client-a", "s", "platform_client_reader"), said))  # the platform administrator who looks at this client


# --- which services stand behind a piece, a file, a job and a setting (directive of 2026-12-28, point 5) ---
# Three addresses are an exception by decision and are not looked at here: /studio/preferences, /studio/selections and /studio/engines. A client
# chooses its voice and its presenter there and the page sends the same ids back.
CLIENT_ROLES = ("tenant_admin", "brand_editor", "sandbox_approver")
NO_MODEL = re.compile(r"\bgpt-|\beleven_|PAID_BUT|LookupError|REAL_ASSET_MISSING: ", re.I)
RAW_MEDIA = ("REAL_ASSET_MISSING: artwork u01 (openai): FAILED PAID_BUT_NOT_STORED: LookupError; the file 0a1b is kept with the paid files if it arrived; "
             "narration u01 (elevenlabs): NOT_SENT STOPPED: art:u01 FAILED. Nothing was put in its place")
MISSING = "A picture and a voice recording for this version are missing, so it was not finished. Nothing was put in its place."
OURS = "Why OpenAI and HeyGen matter for traders"  # what people wrote about a company stays


def clean(x: object) -> None:
    from brain_nexus.core.service_names import NAMES

    said = str(x).replace(OURS, "")
    assert not NAMES.search(said) and not NO_MODEL.search(said), said


def test_missing_media_is_one_plain_sentence():
    from brain_nexus.core.client_words import not_made

    one = "artwork u01 (openai): FAILED PAID_BUT_NOT_STORED: LookupError; a new purchase needs a person"
    assert not_made(RAW_MEDIA) == MISSING == not_made(RAW_MEDIA[:200])  # also when it was cut
    assert not_made(one) == "A picture for this version was ordered, but could not be stored, so it was not finished. Nothing was put in its place."
    assert not_made("The approval was withdrawn. " + one).startswith("The approval was withdrawn. A picture for this version was ordered")
    assert not_made("PAID_BUT_NOT_STORED: LookupError; the file") == "It was ordered, but its file could not be stored."
    for people in ("Status (update): LIVE today", OURS, "Our picture (large): see page 2", "the opening is too long"):
        assert not_made(people) == people


def test_a_piece_tells_a_client_in_words_what_is_missing():
    from brain_nexus.core.plain_reasons import for_client, lifecycle_for_client, stages_for_client

    withdrawn = "The approval was withdrawn. " + RAW_MEDIA.removeprefix("REAL_ASSET_MISSING: ")
    item = {"title": OURS, "status": "held", "status_reason": "APPROVAL_WITHDRAWN: " + RAW_MEDIA, "reason_text": withdrawn, "selected_status": "held",
            "selected_status_reason": RAW_MEDIA, "selected_reason_text": withdrawn,
            "versions": [{"status": "revision_required", "status_reason": OURS, "reason_text": OURS}, {"status": "held", "status_reason": RAW_MEDIA, "reason_text": withdrawn}],
            "timeline": [{"key": "approval", "reason": RAW_MEDIA, "events": [{"kind": "approval_revoked", "detail": RAW_MEDIA}, {"kind": "x", "detail": None}]}],
            "quality": {"holds": [{"reason": RAW_MEDIA}]}, "approval": {"revoked_reason": RAW_MEDIA, "note": OURS}}
    was = copy.deepcopy(item)
    seen = for_client(item)
    clean(seen)
    assert seen["title"] == seen["approval"]["note"] == seen["versions"][0]["reason_text"] == OURS and item == was
    assert seen["reason_text"] == seen["status_reason"] == "The approval was withdrawn. " + MISSING
    assert seen["approval"]["revoked_reason"] == seen["timeline"][0]["events"][0]["detail"] == MISSING
    clean(stages_for_client([{"reason": RAW_MEDIA, "error": {"code": "X", "message": RAW_MEDIA, "recovery": None}}]))
    clean(lifecycle_for_client({"status": "held", "reason": RAW_MEDIA, "required_action": None, "phases": [{"note": RAW_MEDIA}, {"note": None}]}))


RUN = {"topic": OURS, "stages": [
    {"index": 6, "reason": "script written by gpt-6.2-sol from 3 approved fact(s)", "provenance": {"provider_id": "openai", "model_id": "gpt-6.2-sol", "provider_attempted": "openai"},
     "evidence": {"provider_pipeline": {"script": "openai_text", "speech_model": "eleven_multilingual_v2", "client_may": {"motion": ["own", "hyperframes"]}}, "script": {"text": OURS}}},
    {"index": 14, "reason": RAW_MEDIA, "error": {"code": "REAL_ASSET_MISSING", "message": RAW_MEDIA},
     "evidence": {"real_media": {"items": [{"route": {"engine": "openai_image", "reasons": ["OpenAI picture fits", "the selected narrator is elevenlabs"]},
                                            "reason": "PAID_BUT_NOT_STORED: LookupError"}]}}}],
    "invariants": {"spending": {"detail": {"openai_task": {"sent": 1}}}}}


@pytest.mark.parametrize("role", CLIENT_ROLES)
def test_a_production_run_names_no_service_to_a_client(role):
    from brain_nexus.agents.central_brain.production_b9c_router import told

    was = copy.deepcopy(RUN)
    mine = told(person("client-a", "s", role), RUN)
    clean(mine)
    assert mine["topic"] == OURS == mine["stages"][0]["evidence"]["script"]["text"] and RUN == was
    assert mine["stages"][1]["reason"] == MISSING and mine["stages"][0]["evidence"]["provider_pipeline"]["client_may"]["motion"] == ["own", "graphics service"]
    for ours in (person(operator_tenant(), "s", "platform_admin"), person("client-a", None, READER_ROLE), person("client-a", None)):
        assert told(ours, RUN) is RUN


@pytest.mark.parametrize("role", CLIENT_ROLES)
def test_the_same_run_as_a_stored_run_of_the_brain_names_none_either(role):
    from brain_nexus.agents.central_brain.production_b9c import KIND as PRODUCTION

    base = {"spec_workflow_id": None, "plan": {}, "steps": []}
    held = {"piece": {**base, "objective": {"kind": PRODUCTION}, "result": RUN},
            "monitor": {**base, "objective": {"b6f": {"metrics": [{"metric_id": "runway_days of heygen"}]}}, "result": {"holds": ["runway_days of openai: incomplete source"]}},
            "text": {**base, "objective": {"goal": OURS}, "plan": {"spend": {"provider": "openai"}}, "result": {}}}
    svc = SandboxService.__new__(SandboxService)
    svc._brain = SimpleNamespace(view=lambda r, include_events=True: copy.deepcopy(r), store=SimpleNamespace(get=lambda _t, _b, k: held[k]))
    for key in ("piece", "monitor"):
        clean(svc.brain_get(person("client-a", "s", role), key))
        assert "openai" in str(svc.brain_get(person(operator_tenant(), "s", "platform_admin"), key))
    # the run of a piece reads its own text run back here with the rights of its author and stores what it reads: that one is not reworded
    assert svc.brain_get(person("client-a", "s", role), "text")["plan"]["spend"]["provider"] == "openai"


FILE = {"sha256": "a" * 64, "tenant_id": "client-a", "brand_id": "b", "byte_size": 1, "info": {"format": "mp3", "mime_type": "audio/mpeg", "kind": "audio", "byte_size": 1, "sha256": "a" * 64},
        "provenance": {"source": "provider_generated", "provider_id": "elevenlabs", "request_id": "r1", "recorded_by": "provider_ingest:elevenlabs/eleven_multilingual_v2"},
        "label": "PROVIDER-GENERATED audio (elevenlabs/eleven_multilingual_v2, request r1); rights UNKNOWN until a human rights decision"}


def test_a_stored_file_names_neither_its_service_nor_the_model():
    from pydantic import TypeAdapter

    from brain_nexus.core.access_refusals import ASKER
    from brain_nexus.core.client_words import asset
    from brain_nexus.core.service_names import OriginRecord, StoredLabel, stored_label
    from brain_nexus.media.store import StoredAsset

    mine = asset(FILE)
    clean(mine)
    StoredAsset.model_validate(mine)  # the answer has the form it had
    assert mine["label"] == "PROVIDER-GENERATED audio; rights UNKNOWN until a human rights decision"
    assert (mine["provenance"]["provider_id"], mine["provenance"]["recorded_by"], mine["provenance"]["request_id"]) == ("voice service", "provider_ingest", "r1")
    own = {**FILE, "label": OURS, "provenance": {**FILE["provenance"], "provider_id": None, "recorded_by": "person-1"}}
    assert asset(own) == own and stored_label("PROVIDER-GENERATED image (mock/mock-image, request r1); x") == "PROVIDER-GENERATED image (mock/mock-image, request r1); x"
    for asker, told in ((person("client-a"), True), (person(operator_tenant(), "s", "platform_admin"), False)):  # the library and the state of a file
        token = ASKER.set(SimpleNamespace(person=asker))
        try:
            seen = [TypeAdapter(StoredLabel).dump_python(FILE["label"]), TypeAdapter(OriginRecord).dump_python(FILE["provenance"])]
        finally:
            ASKER.reset(token)
        assert seen == ([mine["label"], mine["provenance"]] if told else [FILE["label"], FILE["provenance"]])


@pytest.mark.parametrize("asker,managed,code", [(person("client-a", "s", r), "managed", "MEDIA_STORAGE_NOT_AUTHORIZED") for r in CLIENT_ROLES]
                         + [(person(operator_tenant(), "s", "platform_admin"), None, "CLOUDINARY_NOT_AUTHORIZED")])
def test_the_kind_of_storage_names_no_service_to_a_client(asker, managed, code):
    from pydantic import TypeAdapter

    from brain_nexus.core.access_refusals import ASKER
    from brain_nexus.media.api_models import MediaAssetRecord
    from brain_nexus.sandbox.media_library_router import LibraryStoreHealth

    health = {"managed_provider": None, "managed_state": "REFUSED", "managed_uploads": "REFUSED", "codes": ["CLOUDINARY_NOT_AUTHORIZED"], "working_state": "AVAILABLE",
              "free_bytes": None, "provider_contacted": False}
    token = ASKER.set(SimpleNamespace(person=asker))
    try:
        for kind in ("local", "s3", "cloudinary"):
            told = kind if kind == "local" else managed or kind
            file = TypeAdapter(MediaAssetRecord.model_fields["backend"].rebuild_annotation())
            assert file.dump_python(file.validate_python(kind)) == told  # what is stored is read as it is, only the answer is worded
            assert LibraryStoreHealth(backend=kind, **health).model_dump()["backend"] == told
        assert LibraryStoreHealth(backend="local", **health).model_dump()["codes"] == [code]
    finally:
        ASKER.reset(token)


@pytest.mark.parametrize("role", CLIENT_ROLES)
def test_the_jobs_for_media_name_no_service_to_a_client(role, monkeypatch):
    from brain_nexus.media import media_jobs as mj
    from brain_nexus.sandbox import media_jobs_router

    made = {"provider_inputs": [{"provider_id": "openai", "model_id": "gpt-image-2.6"}], "video": {"presenter": {"presenter": "heygen", "provider_id": "heygen"}}, "title": OURS}
    monkeypatch.setattr(mj, "MediaJobStore", lambda _db: SimpleNamespace(list=lambda *_a, **_k: [{"job_id": "j", "state": "SUCCEEDED", "output": {"result": made}}], events=lambda *_a: []))
    monkeypatch.setattr(media_jobs_router.remote, "status", lambda *_a: {"job_id": "j", "output": {"result": made}})

    class Conn:
        def __enter__(self): return self
        def __exit__(self, *_a): return None
        def execute(self, *_a): return SimpleNamespace(first=lambda: (1,))

    def jobs(p: Principal) -> list:
        svc = Service(p)
        svc.db = SimpleNamespace(scoped=lambda *_a: Conn())
        found = {(r.path, *r.methods): r.endpoint for r in media_jobs_router.build_media_jobs_router(svc).routes}
        prefix = next(k[0] for k in found if k[0].endswith("/jobs"))
        return [found[(prefix, "GET")](brand_id="b", state=None, job_type=None, limit=5, authorization=None)["items"][0],
                found[(prefix + "/{job_id}", "GET")](job_id="j", brand_id="b", authorization=None)]

    for one in jobs(person("client-a", "s", role)):
        clean(one)
        assert one["output"]["result"]["title"] == OURS
    for one in jobs(person(operator_tenant(), "s", "platform_admin")):
        assert one["output"]["result"] == made


@pytest.mark.parametrize("role", CLIENT_ROLES)
def test_the_settings_of_a_client_offer_what_a_service_does_and_take_it_back(role, monkeypatch):
    from brain_nexus.media.provider_pipeline import OPTIONS
    from brain_nexus.sandbox import provider_selection_router as router

    sent: list = []
    view = {"tenant_id": "client-a", "brand_id": None, "problem": None, "version": 1, "updated_by": None, "updated_at": None,
            "settings": [{"key": k, "options": list(v), "chosen": v[0], "in_use": v[-1]} for k, v in OPTIONS.items()] +
                        [{"key": "voice_en", "options": ["Xb7hH8MSUJpSbSDYk0k2"], "chosen": None, "in_use": None}]}
    monkeypatch.setattr(router, "ClientChoices", lambda *_a: SimpleNamespace(get=lambda _p, **_k: view, put=lambda _p, **k: sent.append(k["choice"]) or view))

    def page(p: Principal) -> dict:
        svc = Service(p)
        svc.db = svc.settings = None
        return {next(iter(r.methods)): r.endpoint for r in router.build_provider_options_router(svc).routes if r.path.endswith("provider-options")}

    mine = page(person("client-a", "s", role))
    seen = mine["GET"](tenant_id=None, brand_id=None, authorization=None)
    clean(seen)
    for was, now in zip(view["settings"], seen["settings"], strict=True):
        assert len(set(now["options"])) == len(was["options"])  # every option is still one of its own
        if was["key"] not in router.ProviderOptionsChoice.model_fields:
            continue
        for key, word in zip(was["options"], now["options"], strict=True):
            for given in (word, key):  # the word of the page and the key itself
                mine["PUT"](router.ProviderOptionsUpdate.model_validate({"choice": {was["key"]: given}, "expected_version": 1}), tenant_id=None, brand_id=None, authorization=None)
                assert sent.pop()[was["key"]] == key
    assert page(person(operator_tenant(), "s", "platform_admin"))["GET"](tenant_id="client-a", brand_id=None, authorization=None) is view


@pytest.mark.parametrize("role", CLIENT_ROLES)
def test_a_run_of_the_watch_names_no_service_to_a_client(role):
    from brain_nexus.sandbox.b6f_router import told

    run = {"execution_id": "e", "status": "HELD", "holds": ["runway_days of heygen: incomplete source"], "payload": "Step 4: runway_days of openai", "engine_change": None}
    clean(told(person("client-a", "s", role), run))
    assert told(person(operator_tenant(), "s", "platform_admin"), run) is run
