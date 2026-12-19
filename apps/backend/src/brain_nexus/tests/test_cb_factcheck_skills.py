"""A16 C038 content factual QA (shared by W06 and W11): no DB, no network."""

import hashlib

import pytest

from brain_nexus.agents.central_brain import skills as sk
from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.skills_factcheck import FactCheckInput, content_factual_qa
from brain_nexus.agents.central_brain.skill_base import DraftSentence, KnowledgePoint
from brain_nexus.tests.test_cb_skills import FakeRT

KP = (KnowledgePoint(item_id="k1", text="Risk management means deciding in advance how much you can lose."),
      KnowledgePoint(item_id="k2", text="A stop-loss order closes a position at a pre-set level to limit a loss."))


def _rt():
    return FakeRT(next(i.tools for i in sk.IMPLEMENTATIONS if (i.role_id, i.capability_id) == ("A16", "C038")))


def _inp(sentences, **kw):
    payload = "\n".join(s.text for s in sentences)
    base = dict(payload=payload, payload_sha256=hashlib.sha256(payload.encode()).hexdigest(),
                sentences=tuple(sentences), knowledge=KP, author_role="A15")
    base.update(kw)
    return FactCheckInput(**base)


def test_supported_copy_passes_without_verifying():
    r = content_factual_qa(_rt(), _inp([
        DraftSentence(text="Risk management means deciding in advance how much you can lose.", support=("k1",)),
        DraftSentence(text="A stop-loss order closes a position at a pre-set level.", support=("k2",))]))
    assert r.status is ResultStatus.COMPLETED and r.output.decision == "PASS_TO_NEXT_OWNER"
    assert {c["status"] for c in r.output.claims} == {"BRAND_KNOWLEDGE_ONLY"}  # never VERIFIED
    assert r.output.independent_evidence.startswith("none") and r.output.return_to is None


def test_unsupported_numeric_is_critical():
    r = content_factual_qa(_rt(), _inp([
        DraftSentence(text="Risk management means deciding in advance how much you can lose.", support=("k1",)),
        DraftSentence(text="Most traders lose 70 percent of their accounts within a year.", support=())]))
    assert r.status is ResultStatus.HELD and r.output.decision == "RETURN_TO_DRAFT_OWNER"
    assert len(r.output.critical_unsupported) == 1 and r.output.return_to == "A15"


def test_fabricated_reference_returns_to_author():
    r = content_factual_qa(_rt(), _inp([
        DraftSentence(text="Risk management means deciding in advance how much you can lose.", support=("k9",))]))
    assert r.output.fabricated_references == ("k9",) and r.output.decision == "RETURN_TO_DRAFT_OWNER"
    assert r.output.claims[0]["status"] == "UNSUPPORTED"


def test_prohibited_claim_blocks():
    r = content_factual_qa(_rt(), _inp([
        DraftSentence(text="This method is guaranteed to double your money.", support=("k1",))]))
    assert r.status is ResultStatus.HELD and r.output.decision == "BLOCKED" and r.output.return_to is None


def test_self_check_refused():
    with pytest.raises(PermissionError):
        content_factual_qa(_rt(), _inp([DraftSentence(text="Risk management matters a lot.", support=("k1",))],
                                       author_role="A16"))


def test_hash_mismatch_refused():
    inp = _inp([DraftSentence(text="Risk management matters a lot.", support=("k1",))])
    with pytest.raises(ValueError):
        content_factual_qa(_rt(), inp.model_copy(update={"payload_sha256": "0" * 64}))


def test_support_mismatch_detected():
    r = content_factual_qa(_rt(), _inp([
        DraftSentence(text="Central banks publish inflation targets every quarter.", support=("k2",))]))
    assert r.output.claims[0]["status"] == "SUPPORT_MISMATCH" and r.output.decision == "RETURN_TO_DRAFT_OWNER"


def test_labelled_opinion_is_not_a_claim():
    r = content_factual_qa(_rt(), _inp([
        DraftSentence(text="Risk management means deciding in advance how much you can lose.", support=("k1",)),
        DraftSentence(text="In our view, a written plan helps beginners stay calm.", support=())]))
    assert r.output.decision == "PASS_TO_NEXT_OWNER" and len(r.output.opinions) == 1
    assert any(c["kind"] == "OPINION" and c["status"] == "OPINION_LABELLED" for c in r.output.claims)
