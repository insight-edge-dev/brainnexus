# B6-H — Brand memory intelligence (sandbox, pre-T00)

Status: IMPLEMENTED + TESTED in the sandbox (lane branch `batch6/b6-h-memory`). Not VERIFIED: needs a named
independent human reviewer. All data and vectors are **synthetic**; nothing here is evidence for a gate.

## What
| Area | Where |
|---|---|
| Chunking (paragraph → sentence, hard split with overlap), NFKC normalization, content + normalized SHA-256 | `memory/embeddings.py` |
| `SyntheticHashingEmbedder` (signed feature hashing, L2, `synthetic=True`) | `memory/embeddings.py` |
| `GatewayEmbedder` — the only provider path; wraps `BudgetedHandle.execute` / `ProviderGateway.execute`. Non-mock provider → `REAL_EMBEDDING_DISABLED` *before* any call; non-synthetic response refused; wrong dimension refused (no pad/truncate) | `memory/embeddings.py` |
| Ingestion with provenance (source kind/ref, actor, origin human/model/system, model id, approval state, trust, domain, TTL), embedding-job records, audited | `memory/intelligence.py` |
| Semantic retrieval `search` / `verified_knowledge` — tenant + brand (authorize_brand + FORCE RLS) + property scoped | `memory/intelligence.py` |
| Context ranking (relevance, recency, approval, origin trust) | `memory/ranking.py` |
| Exact (normalized hash) + near (cosine distance ≤ 0.25) duplicates | `MemoryIntelligence.duplicates` |
| Independent human review (self-approval and non-human refused), revocation (audited, idempotent), TTL expiry | `review`, `revoke`, `search(now=)` |
| Feedback events, per-topic learning summary (model-origin feedback is not learned from) | `record_feedback`, `feedback`, `learning_summary` |
| Optimization proposals (`PROPOSED` only, `auto_apply=false`, DB-enforced) | `derive_proposals`, `proposals` |
| Synthetic labelled eval set (10 docs / 8 queries, fictional brand) + recall@k / precision@k / MRR | `memory/evaluation.py` |
| Read-only API `GET /sandbox/v1/memory/{search,feedback,learning,proposals,jobs}` | `memory/sandbox_router.py` |
| Migration `0012_memory_embeddings` (down_revision `0011_staging_usage`, relinearized at integration) | `migrations/versions/0012_memory_embeddings.py` |

Invariant: model output enters as `approval_state=PENDING` (DB CHECK: a model-origin chunk can never start APPROVED),
is returned with `verification=UNVERIFIED` and `verified_financial_knowledge=false`, and never appears in
`verified_knowledge` until an independent human `brand_editor` approves it. Quarantined/untrusted input, revoked,
expired and rejected items are never retrieval candidates.

## Schema (0013)
Brand-scoped FORCE RLS (`tenant_id = app.tenant_id AND brand_id = app.brand_id`) on all seven tables.
Append-only (SELECT/INSERT + `forbid_mutation`): `memory_chunks`, `memory_chunk_reviews`, `memory_revocations`,
`memory_embeddings`, `memory_feedback`, `memory_proposals`. `memory_embedding_jobs` has UPDATE guarded by a trigger
(`PENDING → SUCCEEDED|REFUSED|FAILED`, identity immutable). `memory_embeddings`: `vector(VECTOR_DIM)`,
`CHECK (NOT (synthetic AND of_record))`.

**Vector dimension**: `VECTOR_DIM = 64` in `memory/embeddings.py`, read by the migration. It is the sandbox
dimension of the local synthetic embedder, **not** any provider model's. No provider embedding model is chosen
(PENDING_OWNER). Adopting one = a new migration with that model's dimension + a re-embedding job. The existing
`memory_items.embedding vector(8)` is untouched. No ANN index (exact scan at sandbox volume).

## Requirement mapping (mapping only; not claimed satisfied)
Task T05 "Database and memory" (docs/h0/TASK_ALLOCATION.csv; QA refs QA501-Q02-02, QA501-Q07-01). AGENTS.md
must-test invariant "cross-brand memory access denied"; architecture rules "per-brand memory by default; cross-brand
sharing disabled; untrusted input quarantined". Requirement text for the QA refs was not re-read in this lane.

## Limits / blocked
- Real embeddings: DISABLED (no approved provider, model, price or cap). Through the gateway, the synthetic mock
  adapter returns 8-dim vectors, so the store records the job `REFUSED / EMBEDDING_DIM_MISMATCH` (tested): no padding.
- Ranking weights, near-duplicate threshold, stale age (180 d) are sandbox defaults, not owner-approved policy.
- Eval metrics measure the lexical synthetic embedder only (recall@3 ≈ 0.81 on the synthetic set).
- No capability registered as an executable pair (no registry mapping was claimed in this lane).
- Central Brain does not consume `MemoryIntelligence` yet (`brand_memory.BrandMemory` remains its memory).

## Proposed ADR text (for DECISIONS.md, owner to accept)
"ADR-B6H: Brand memory chunks and embeddings live in append-only, brand-scoped FORCE-RLS tables. Embeddings are
produced only through the provider gateway; real embedding requests stay disabled until an owner approves a provider,
model, dimension and cap. Synthetic vectors can never be embeddings of record. Model output is UNVERIFIED until an
independent human approves it; memory-derived proposals are never applied automatically."

## Rollback
`alembic downgrade 0010_provider_requests` (drops the seven tables + the job guard function); revert the two
`# Batch 6 lane H` lines in `app.py`; delete `memory/{embeddings,intelligence,ranking,evaluation,sandbox_router}.py`
and `tests/test_memory_b6_*.py`. Existing `memory_items` data is unaffected.
