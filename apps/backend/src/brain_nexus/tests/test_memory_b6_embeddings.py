"""B6-H (DB-free): chunking, normalization, hashing, synthetic embedder, gateway embedder refusal, ranking, evaluation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from brain_nexus.connectors.provider_types import Operation, ProviderRequest, ProviderResponse, Usage
from brain_nexus.memory import embeddings as em
from brain_nexus.memory.evaluation import CORPUS, QUERIES, SYNTHETIC, evaluate, local_retriever
from brain_nexus.memory.ranking import rank, verification


def test_normalize_and_hash_are_stable_across_case_space_and_punctuation():
    a, b = "Short  VIDEOS, under 60 seconds!", "short videos under 60 seconds"
    assert em.normalize(a) == em.normalize(b)
    assert em.sha256(em.normalize(a)) == em.sha256(em.normalize(b))
    assert em.sha256(a) != em.sha256(b)  # content hash is exact; normalized hash is for duplicates
    assert em.normalize("3.5% fee") == "3.5% fee"  # numbers keep their decimal point


def test_chunking_respects_limits_paragraphs_and_overlap():
    assert em.chunk("   ") == []
    text = "First para one. Second sentence.\n\nNew paragraph here."
    assert em.chunk(text, max_chars=60, overlap=10) == ["First para one. Second sentence.", "New paragraph here."]
    long = "x" * 1300
    parts = em.chunk(long, max_chars=600, overlap=80)
    assert all(len(p) <= 600 for p in parts) and len(parts) == 3
    with pytest.raises(ValueError):
        em.chunk("abc", max_chars=10)


def test_synthetic_embedder_is_deterministic_normalized_and_labelled():
    e = em.SyntheticHashingEmbedder()
    b = e.embed(["brand tone is calm", "brand tone is calm"])
    assert b.synthetic is True and b.embedder_id.startswith("synthetic-")
    assert b.vectors[0] == b.vectors[1] and len(b.vectors[0]) == em.VECTOR_DIM
    assert abs(sum(x * x for x in b.vectors[0]) - 1.0) < 1e-4
    near = em.cosine_distance(e.vector("Short vertical videos perform best on weekends"),
                              e.vector("short vertical videos perform best on weekends!"))
    far = em.cosine_distance(e.vector("Short vertical videos perform best"), e.vector("teal and sand logo colours"))
    assert near < 0.01 < far


def _resp(req: ProviderRequest, dim: int, synthetic: bool = True) -> ProviderResponse:
    return ProviderResponse(idempotency_key=req.idempotency_key, provider_id=req.provider_id, model_id=None,
                            operation=Operation.EMBEDDING, embeddings=tuple((0.5,) * dim for _ in req.input_texts),
                            usage=Usage(), synthetic=synthetic)


def test_gateway_embedder_refuses_real_providers_before_any_call():
    calls = []
    g = em.GatewayEmbedder(execute=lambda r: calls.append(r), tenant_id="t", brand_id="b", correlation_id="c",
                           provider_id="openai")
    with pytest.raises(em.EmbeddingRefused) as ei:
        g.embed(["hello"])
    assert ei.value.reason == "REAL_EMBEDDING_DISABLED" and calls == [] and g.calls == 0
    assert em.REAL_EMBEDDINGS_ENABLED is False


def test_gateway_embedder_refuses_non_synthetic_and_wrong_dimension():
    g = em.GatewayEmbedder(execute=lambda r: _resp(r, em.VECTOR_DIM, synthetic=False), tenant_id="t", brand_id="b",
                           correlation_id="c")
    with pytest.raises(em.EmbeddingRefused, match="REAL_EMBEDDING_DISABLED"):
        g.embed(["hello"])
    g = em.GatewayEmbedder(execute=lambda r: _resp(r, 8), tenant_id="t", brand_id="b", correlation_id="c")
    with pytest.raises(em.EmbeddingRefused, match="EMBEDDING_DIM_MISMATCH"):
        g.embed(["hello"])
    seen = []
    g = em.GatewayEmbedder(execute=lambda r: seen.append(r) or _resp(r, em.VECTOR_DIM), tenant_id="t", brand_id="b",
                           correlation_id="c")
    out = g.embed(["a", "b"])
    assert out.synthetic and len(out.vectors) == 2 and seen[0].operation is Operation.EMBEDDING
    assert seen[0].input_texts == ("a", "b") and seen[0].provider_id == "mock"


def test_ranking_prefers_relevance_then_approval_and_recency_and_drops_irrelevant():
    now = datetime.now(timezone.utc)
    base = {"origin": "human", "created_at": now}
    c = [{**base, "chunk_id": "pending", "distance": 0.2, "approval": "PENDING"},
         {**base, "chunk_id": "approved", "distance": 0.2, "approval": "APPROVED"},
         {**base, "chunk_id": "old", "distance": 0.2, "approval": "APPROVED", "created_at": now - timedelta(days=365)},
         {**base, "chunk_id": "irrelevant", "distance": 0.99, "approval": "APPROVED"},
         {**base, "chunk_id": "rejected", "distance": 0.0, "approval": "REJECTED"}]
    got = [r["chunk_id"] for r in rank(c, now, 10)]
    assert got[0] == "approved" and set(got) == {"approved", "old", "pending"}  # rejected never ranked
    model = rank([{**base, "chunk_id": "m", "distance": 0.2, "approval": "PENDING", "origin": "model"}], now, 1)[0]
    assert model["ranking"]["trust"] == 0.5
    assert verification("PENDING") == "UNVERIFIED" and verification("NOT_REQUIRED") == "UNVERIFIED"
    assert verification("APPROVED") == "VERIFIED"


def test_synthetic_eval_dataset_and_metrics():
    assert SYNTHETIC is True and len(CORPUS) == 10 and len(QUERIES) == 8
    assert all(rel <= set(CORPUS) for _, rel in QUERIES)
    perfect = evaluate(lambda q, k: sorted(next(r for qq, r in QUERIES if qq == q))[:k], k=1)
    assert perfect.precision_at_k == 1.0 and perfect.mrr == 1.0
    none = evaluate(lambda q, k: [], k=3)
    assert (none.recall_at_k, none.precision_at_k, none.mrr) == (0.0, 0.0, 0.0)
    rep = evaluate(local_retriever(), k=3).as_dict()
    assert rep["synthetic"] is True and rep["queries"] == 8
    # Measured on the synthetic set (lexical hashing embedder): a floor, not a claim about any real model.
    assert rep["recall_at_k"] >= 0.75 and rep["mrr"] >= 0.6
