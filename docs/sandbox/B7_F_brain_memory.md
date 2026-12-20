# B7-F — Central Brain ↔ brand memory, embedding spaces (sandbox, pre-T00)

Status: IMPLEMENTED + TESTED in the sandbox (branch `batch7/b7-f-brain-memory`). Not VERIFIED: a named independent
human reviewer is still needed. Every vector is **synthetic** (local hashing embedder). Nothing here is gate evidence.

## What
| Area | Where |
|---|---|
| Retrieval adapter `BrainMemoryRetrieval.evidence(...)`: query = objective topic + keywords; candidates must carry an objective topic tag; ranked (`ranking.rank`), `MIN_RELEVANCE` 0.10, ≤ 6 items, ≤ 3 claim points | `memory/retrieval.py` |
| Isolation: `authorize_brand` + FORCE RLS tenant/brand + property (brand-wide or the principal's property) | same |
| Live only: quarantined, revoked, expired, rejected chunks never retrieved (shared `_LIVE` predicate) | same |
| Approved knowledge only for claims: `claim_support` = human-APPROVED and not model-origin and not prior content; everything else `context_only` with a reason; `verified_financial_knowledge` only for claim-support financial items | same |
| Provenance: chunk id, content/normalized/document SHA-256, space id, source, origin, approval; `evidence_sha256` | same |
| Prior-content duplicates (exact hash / cosine ≤ 0.25 among `content` chunks) for the objective and, at finalize, the draft | `similar_content` |
| Feedback per topic (human/system only) + topic `PROPOSED` proposals (read-only) | `evidence()` |
| Retrieval quality summary (candidates, kept, claim support, mean relevance, keyword coverage) + content grounding at finalize (material claims citing memory, unsupported claims; from the existing A43/A22 claim ledger) | `evidence()`, `b7f_result_summary` |
| Context item `memory_evidence` (trust `untrusted`, source `db:memory_chunks+memory_embeddings`, `ref_ids = mem:<chunk>`) for whatsapp/youtube objectives; instruction-like chunks go to `retrieval_quarantine` | `agents/central_brain/context.py` |
| W12/W09/W08 builders see claim-support chunks appended to `topic_knowledge` as `mem:<chunk_id>` points (existing items first); A43/A22 resolve them to `memory_chunk:<id>#sha256=<16>` source refs | `service.py` block `# Batch 7 lane F` |
| Finalize (W12/W09/W08, AWAITING_APPROVAL only): draft duplicates, draft stored as quarantined PENDING model-origin `content` chunk, `result.memory_evidence` summary + a `memory` event | same |
| Embedding-space registry + every embedding bound to one space | `memory/spaces.py`, migration `0015_memory_spaces` |

**Unchanged when memory is empty or irrelevant**: `evidence()` returns `None`, no context item is added, so
`context_version`, plans, step inputs and digests are byte-identical (tested). W06 gets the context item only (its
calendar-grounded `prefer_ids` knowledge is not augmented).

## Embedding spaces (0015, down_revision `0012_memory_embeddings`)
`memory_embedding_spaces(space_id, tenant_id NULL=global, provider, model_id, dim, normalization l2|none,
status PROPOSED|VERIFIED|DISABLED, synthetic, verified_by, verified_at, docs_ref)`; CHECK: non-synthetic needs a
model id; non-synthetic `VERIFIED` needs `verified_by` + `verified_at`. FORCE RLS, SELECT policy
`tenant_id IS NULL OR tenant_id = app.tenant_id`; app role SELECT only. Seed: `synthetic-hash-v1` (64, l2, synthetic,
VERIFIED = the deterministic test space). `memory_embeddings`: `space_id` (= `embedder_id`, CHECK), composite FK
`(space_id, dim)`, `CHECK (vector_dims(embedding) = dim)`, column now dimension-less `vector`. Code check
`spaces.require_usable` before every store and similarity query (unregistered / disabled / dim mismatch /
synthetic mismatch / unverified real space → `EmbeddingRefused`).

Real spaces: configuration only (`BN_MEMORY_EMBEDDING_PROVIDER|MODEL_ID|DIM`, local); `configured_space()` returns at
most `PROPOSED`. Candidates `text-embedding-3-small` (1536) and `text-embedding-3-large` (3072), status
**DOCS_READ_UNVERIFIED** (OpenAI docs read 2026-12-20, as given to this lane; not verified against the API, no price,
no cap). `REAL_EMBEDDINGS_ENABLED = False` stays.

## Requirement mapping (mapping only; not claimed satisfied)
T05 "Database and memory" (QA501-Q02-02, QA501-Q07-01); AGENTS.md invariants "cross-brand memory access denied",
"untrusted input quarantined"; context policy `policy.retrieved_text_is_data` (QA501-Q08-02); ADR-0020 financial
content (approved knowledge only). Requirement texts were not re-read in this lane.

## Limits / blocked
- Synthetic lexical embedder: relevance is lexical; `MIN_RELEVANCE`, duplicate threshold, item caps are sandbox
  defaults, not owner policy. Real embeddings need: owner-chosen model + dimension, human verification of the space
  row, gateway gates, approved price and cap (all PENDING).
- W09 with three short synthetic notes: script is memory-grounded, the run then holds at the existing caption
  reading-rate QA. W08 with three notes holds (too thin for chapters): nothing invented.
- No new capability registered (connection work only).
- `GatewayEmbedder` (mock, 8 dims) remains refused (`EMBEDDING_DIM_MISMATCH`); its space is not registered.

## Proposed ADR text (owner to accept)
"ADR-B7F: Embeddings are bound to a registered embedding space (provider, model, dimension, normalization); vectors of
different spaces are never compared (DB FK/CHECK + code check). A real space becomes usable only after a named human
verifies it. The Central Brain uses brand memory only through the retrieval adapter: approved, human-origin knowledge
may support claims; model-origin or unapproved memory is context only."

## Rollback
`alembic downgrade 0012_memory_embeddings` (valid while only the 64-dim synthetic space holds vectors); revert the
`# Batch 7 lane F` block in `service.py` and the two marked hunks in `context.py`; revert the `require_usable`/
`space_id` hunks in `memory/intelligence.py`; delete `memory/{retrieval,spaces}.py`, `tests/test_b7f_*.py`.
