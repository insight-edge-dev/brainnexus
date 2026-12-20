/**
 * SYNTHETIC lane H brand memory samples for Offline Demo Mode (shapes: contracts/pending.ts MemoryList rows, from the
 * lane H branch's memory/intelligence.py). One human-approved brand item, one model-origin financial item that stays
 * UNVERIFIED (never verified financial knowledge). Real embeddings are DISABLED; the embedder id is a placeholder.
 * Nothing here is evidence or real brand knowledge.
 */
import type { MemoryFeedbackItem, MemoryJobItem, MemoryLearningItem, MemoryList, MemoryProposalItem, MemorySearchItem } from "../contracts/pending";

const BRAND = "brand-synthetic-a";
const AT = "2026-12-18T09:00:00.000Z";
const EMBEDDER = "synthetic-hash-embedder-sample";

function list<T>(items: T[]): MemoryList<T> {
  return { brand_id: BRAND, items, real_embeddings: "DISABLED", embedder_id: EMBEDDER, synthetic: true };
}

export const MOCK_MEMORY_SEARCH: MemoryList<MemorySearchItem> = list([
  {
    chunk_id: "00000000-0000-4000-8000-0000000d0001",
    content: "Sample brand voice note: plain language, no hype (offline sample).",
    score: 0.91,
    ranking: { similarity: 0.88, recency: 0.9, approval_boost: 0.1 },
    distance: 0.12,
    domain: "brand",
    tags: ["voice"],
    property_id: null,
    verification: "VERIFIED",
    verified_financial_knowledge: false,
    provenance: { source_kind: "manual", source_ref: "sample:brand-guide", actor_id: "sample-editor", created_at: AT, approval_state: "APPROVED", origin: "human", model_id: null, expires_at: null },
    synthetic: true,
  },
  {
    chunk_id: "00000000-0000-4000-8000-0000000d0002",
    content: "Sample model-drafted claim about fees (offline sample; unreviewed).",
    score: 0.64,
    ranking: { similarity: 0.7, recency: 0.9, approval_boost: 0 },
    distance: 0.3,
    domain: "financial",
    tags: ["claim"],
    property_id: null,
    verification: "UNVERIFIED",
    verified_financial_knowledge: false,
    provenance: { source_kind: "model_output", source_ref: "sample:execution", actor_id: "sample-operator", created_at: AT, approval_state: "PENDING", origin: "model", model_id: "mock", expires_at: null },
    synthetic: true,
  },
]);

export const MOCK_MEMORY_FEEDBACK: MemoryList<MemoryFeedbackItem> = list([
  { feedback_id: "00000000-0000-4000-8000-0000000d0101", subject_ref: "sample:draft-1", chunk_id: null, signal: "positive", score: 0.8, topic: "voice", note: null, actor_id: "sample-editor", origin: "human", synthetic: true, created_at: AT },
]);

export const MOCK_MEMORY_LEARNING: MemoryList<MemoryLearningItem> = list([{ topic: "voice", events: 1, mean_score: 0.8, positive: 1, negative: 0, synthetic: true }]);

export const MOCK_MEMORY_PROPOSALS: MemoryList<MemoryProposalItem> = list([
  {
    proposal_id: "00000000-0000-4000-8000-0000000d0201",
    kind: "refresh_stale",
    title: "Review stale memory (sample)",
    rationale: "Sample proposal: never auto-applied; a human decides.",
    evidence: { chunk_ids: ["00000000-0000-4000-8000-0000000d0001"] },
    status: "PROPOSED",
    auto_apply: false,
    generated_by: "memory.derive_proposals.v1",
    synthetic: true,
    created_at: AT,
  },
]);

export const MOCK_MEMORY_JOBS: MemoryList<MemoryJobItem> = list([
  { job_id: "00000000-0000-4000-8000-0000000d0301", chunk_id: "00000000-0000-4000-8000-0000000d0001", embedder_id: EMBEDDER, state: "DONE", reason: null, synthetic: true },
]);
