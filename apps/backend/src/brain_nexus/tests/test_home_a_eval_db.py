"""Home lane A, DB-backed (disposable test DB, no network): staging-eval ``inputs`` (gap G4) and the mock-only
modality evaluation (text, image, embedding, speech) through the provider gateway."""

from __future__ import annotations

import pytest

from brain_nexus.agents.central_brain.intelligence.evaluation import SAMPLE_INPUTS
from brain_nexus.analytics import content_eval_modalities as cem
from brain_nexus.connectors.mock_adapter import MockAdapter
from brain_nexus.connectors.provider_gateway import ProviderGateway
from brain_nexus.tests.conftest import principal
from brain_nexus.tests.test_b7a_staging_eval_db import _no_network, api  # noqa: F401 - fixtures


# ---- modality evaluation through the gateway --------------------------------------------------------------------
def test_every_modality_passes_through_the_gateway_with_reservations(db, settings):
    gw = ProviderGateway(db, settings, mock_adapter=MockAdapter())
    p = principal()
    ex = cem.gateway_executor(gw, p)
    rep = cem.run_modalities(ex, tenant_id=p.scope.tenant_id, brand_id=p.scope.brand_id, replay=ex)
    assert [r.status for r in rep.results] == ["PASS"] * 4, [r.as_dict() for r in rep.results]
    assert rep.synthetic and not rep.live_validated and rep.network_calls == 0
    assert gw.real_adapter_constructions == 0 and gw.real_calls == {}
    # four gateway executions; the embedding replay is served from the idempotency ledger (no second adapter call)
    assert gw.mock_adapter.calls == 4
    img = next(r for r in rep.results if r.modality == "image")
    assert img.request_summary["options"]["size"] == "1024x1536"  # 1080x1920 frame -> nearest standard portrait


def test_modality_inputs_are_validated(db, settings):
    gw = ProviderGateway(db, settings, mock_adapter=MockAdapter())
    p = principal()
    ex = cem.gateway_executor(gw, p)
    rep = cem.run_modalities(ex, tenant_id=p.scope.tenant_id, brand_id=p.scope.brand_id,
                             modalities=["image", "speech"],
                             inputs={"image": {"frame_width": 0}, "speech": {"script": "x" * 2001}})
    assert [r.status for r in rep.results] == ["ERROR", "ERROR"]
    assert all(r.problems[0].startswith("INPUT_INVALID") for r in rep.results)
    with pytest.raises(cem.ModalityInputError):
        cem.run_modalities(ex, tenant_id="t", brand_id=None, modalities=["video"])


def test_blocked_text_fails_the_text_check():
    def answer(req):
        from brain_nexus.connectors.mock_adapter import MockAdapter as M

        r = M().answer(req.model_copy(update={"model_id": "mock-text"}))
        return r.model_copy(update={"output_text": "Guaranteed returns of 12% every month!"})

    rep = cem.run_modalities(answer, tenant_id="t", brand_id=None, modalities=["text"])
    assert rep.results[0].status == "FAIL" and "policy.no_guaranteed_outcomes" in rep.results[0].problems


# ---- API: inputs on /evaluations (G4) and /modality-evaluations ---------------------------------------------------
def test_api_evaluation_accepts_bounded_inputs(api):
    custom = {**SAMPLE_INPUTS["brain_evaluation"]}
    body = {"mode": "mock", "task_kinds": ["brain_evaluation"], "inputs": {"brain_evaluation": custom}}
    r = api("POST", "/evaluations", key="ha-eval-1", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["synthetic"] and r.json()["aggregate"]["real_provider_calls"] == 0


@pytest.mark.parametrize("inputs,status", [
    ({"brain_evaluation": {"nope": 1}}, 422),                                    # fails the task's input model
    ({"brain_financial_claims": SAMPLE_INPUTS["brain_financial_claims"]}, 422),  # not a selected task
    ({"brain_nope": {}}, 422),                                                   # pattern ok, unknown task
    ({"Bad-Key": {}}, 422),                                                      # key pattern
    ({"brain_evaluation": {"x": "y" * 40_000}}, 422),                            # > 32 KiB
    ({"brain_evaluation": {"a": {"b": {"c": {"d": {"e": {"f": {"g": {"h": {}}}}}}}}}}, 422),  # too deep
    ({"brain_evaluation": "not an object"}, 422),
])
def test_api_evaluation_rejects_bad_inputs(api, inputs, status):
    body = {"mode": "mock", "task_kinds": ["brain_evaluation"], "inputs": inputs}
    assert api("POST", "/evaluations", key=f"ha-bad-{abs(hash(str(inputs)))}", json=body).status_code == status


def test_api_unknown_input_task_without_selection(api):
    body = {"mode": "mock", "inputs": {"brain_nope": {}}}
    r = api("POST", "/evaluations", key="ha-unknown-1", json=body)
    assert r.status_code == 422 and r.json()["error_code"] == "UNKNOWN_TASK"


def test_api_modality_evaluation_mock_only_idempotent(api):
    r = api("POST", "/modality-evaluations", key="ha-mod-1", json={})
    assert r.status_code == 200, r.text
    rep = r.json()
    assert rep["counts"] == {"PASS": 4, "FAIL": 0, "HELD": 0, "ERROR": 0, "total": 4}
    assert rep["synthetic"] is True and rep["network_calls"] == 0 and rep["provider_id"] == "mock"
    assert api("POST", "/modality-evaluations", key="ha-mod-1", json={}).json() == rep
    assert api("POST", "/modality-evaluations", key="ha-mod-2", json={"mode": "real"}).status_code == 422
    assert api("POST", "/modality-evaluations", key="ha-mod-3",
               json={"modalities": ["image"], "inputs": {"speech": {}}}).status_code == 422
    one = api("POST", "/modality-evaluations", key="ha-mod-4",
              json={"modalities": ["image"], "inputs": {"image": {"frame_width": 1280, "frame_height": 720}}}).json()
    assert one["results"][0]["request"]["options"]["size"] == "1536x1024"
    assert api("POST", "/modality-evaluations", key="ha-mod-5", who="client", json={}).status_code == 403
