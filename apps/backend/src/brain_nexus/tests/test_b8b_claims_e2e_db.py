"""B8-B (DB-backed): the claims pipeline inside real W12 / W09 Central Brain runs (deterministic engine mode, no
provider handle on the review steps, so no request is made). A brand of its own (``brand-f8b``) with approved,
human-origin synthetic memory chunks. Run via ./dev.sh test backend."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain.context import topic_tags
from brain_nexus.agents.central_brain.contracts import ObjectiveRequest
from brain_nexus.agents.central_brain.intent import normalize as objective_normalize
from brain_nexus.agents.central_brain.service import CentralBrain
from brain_nexus.memory.intelligence import MemoryIntelligence
from brain_nexus.tests.conftest import T1, principal

FB = "brand-f8b"
OBJ = "Create educational WhatsApp content explaining sourdough bread baking basics"
FACTS = (
    "A sourdough starter is a mix of flour and water that wild yeast and bacteria ferment over several days.",
    "Sourdough bread dough rises more slowly than dough made with baker's yeast, so baking needs patience.",
    "Feeding the sourdough starter regularly with fresh flour and water keeps the bread culture active.",
)


def req(objective, platform="whatsapp"):
    return ObjectiveRequest(objective=objective, brand_id=FB, platform=platform, channel_id=f"{FB}-{platform}-1")


@pytest.fixture(scope="module")
def brain(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand F8B (b8b)') ON CONFLICT DO NOTHING"),
                  {"b": FB, "t": T1})
    tags = topic_tags(objective_normalize(req(OBJ), False).keywords)
    m = MemoryIntelligence(db, settings)
    ed = principal(actor="f8b-editor-1", roles=("brand_editor",), brand=FB, prop=None, human=True)
    for i, fact in enumerate(FACTS):
        m.ingest(ed, FB, fact, source_kind="brand_document", source_ref=f"doc:f8b-{i}", origin="human",
                 domain="brand", tags=tags)
    return CentralBrain(db, settings)


def pub():
    return principal(actor="f8b-pub", roles=("publisher",), brand=FB, prop=None)  # the whole brand: it has no property


def step_out(view, cap):
    return next(s for s in view["steps"] if s["capability_id"] == cap)["output"]


def test_w12_run_exposes_claims_pipeline_in_step_and_result(brain):
    _, v = brain.submit(pub(), req(OBJ), f"idem-{uuid.uuid4()}", "corr-f8b")
    assert v["status"] == "AWAITING_APPROVAL" and v["spec_workflow_id"] == "W12", v["failure"]
    review = step_out(v, "C034")
    rep = review["claims_pipeline"]
    assert review["decision"] == "HOLD_FOR_HUMAN_APPROVAL" and rep["requires_human_approval"] is True
    assert rep["mode"] == "deterministic" and rep["ai_generated"] is False and rep["model_can_verify"] is False
    assert rep["summary"]["verified"] == 0 and rep["claims"]
    supported = [c for c in rep["claims"] if c["verdict"] == "SUPPORTED"]
    assert supported and all(any(s["usage"] == "claim_support" and s["evidence_id"].startswith("mem:")
                                 for s in c["sources"]) for c in supported)
    assert all(t["source"] == "deterministic" for t in rep["tasks"])
    assert v["result"]["claims_pipeline"]["report_sha256"] == rep["report_sha256"]
    assert any(e["kind"] == "policy" and e["payload"].get("claims_pipeline_sha256") == rep["report_sha256"]
               for e in v["events"])


def test_repeat_w12_run_reports_prior_content_duplicates(brain):
    _, v = brain.submit(pub(), req(OBJ), f"idem-{uuid.uuid4()}", "corr-f8b-2")
    rep = step_out(v, "C034")["claims_pipeline"]
    assert rep["duplicates"] and {d["store"] for d in rep["duplicates"]} <= {"memory_items", "memory_chunks"}
    assert any(f["rule"] == "claims_pipeline.duplicate_prior_content" and f["severity"] == "INFO"
               for f in rep["findings"])
    assert v["status"] in ("AWAITING_APPROVAL", "HELD")  # advisory: duplicates never approve or block by themselves


def test_w09_inspection_carries_the_report_when_reached(brain):
    obj = "Create an educational YouTube Short explaining sourdough bread baking basics"
    _, v = brain.submit(pub(), req(obj, platform="youtube"), f"idem-{uuid.uuid4()}", "corr-f8b-w09")
    assert v["spec_workflow_id"] == "W09"
    qa = next((s for s in v["steps"] if s["capability_id"] == "C039" and s.get("output")), None)
    if qa is None:  # held earlier at the existing caption QA (synthetic notes): nothing to inspect
        assert v["status"] == "HELD"
        return
    rep = qa["output"]["claims_pipeline"]
    assert rep["requires_human_approval"] is True and rep["summary"]["verified"] == 0
