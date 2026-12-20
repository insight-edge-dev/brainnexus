/**
 * LOCAL types still missing from packages/contracts/openapi.json (Batch 7 lane G review of the Batch 6 regeneration).
 * Everything the generated contract now types (auth /auth/v1/*, BrainTaskReadiness*, MemoryList envelope, all
 * /sandbox/v1/creative/* responses since Batch 7 lane C) is imported
 * from `generated.ts` instead and was removed here. What remains:
 * - TODO-regen (memory rows): the generated `MemoryList.items` is `Record<string, unknown>[]`; the row shapes below are
 *   transcribed from lane H `memory/intelligence.py`. Delete once the backend declares typed item models.
 * Do not add anything invented.
 */

import type { MemoryList as GeneratedMemoryList } from "./generated";

// ---- lane H: brand memory rows (TODO-regen: envelope is generated MemoryList, rows untyped there) ---------------

/** The generated envelope with its untyped `items` narrowed to one row type. */
export type MemoryList<T> = Omit<GeneratedMemoryList, "items"> & { items: T[] };

export type MemoryDomain = "general" | "brand" | "audience" | "performance" | "financial";
export const MEMORY_DOMAINS: MemoryDomain[] = ["general", "brand", "audience", "performance", "financial"];

export interface MemoryProvenance {
  source_kind: string;
  source_ref: string;
  actor_id: string | null;
  created_at: string;
  approval_state: string;
  origin: string;
  model_id: string | null;
  expires_at: string | null;
}

export interface MemorySearchItem {
  chunk_id: string;
  content: string;
  score: number;
  ranking: Record<string, unknown>;
  distance: number;
  domain: string;
  tags: string[];
  property_id: string | null;
  verification: "VERIFIED" | "UNVERIFIED";
  verified_financial_knowledge: boolean;
  provenance: MemoryProvenance;
  synthetic: boolean;
}

export interface MemoryFeedbackItem {
  feedback_id: string;
  subject_ref: string | null;
  chunk_id: string | null;
  signal: string;
  score: number | null;
  topic: string | null;
  note: string | null;
  actor_id: string | null;
  origin: string;
  synthetic: boolean;
  created_at: string;
}

export interface MemoryLearningItem {
  topic: string;
  events: number;
  mean_score: number | null;
  positive: number;
  negative: number;
  synthetic: boolean;
}

export interface MemoryProposalItem {
  proposal_id: string;
  kind: string;
  title: string;
  rationale: string;
  evidence: unknown;
  status: string;
  auto_apply: boolean;
  generated_by: string;
  synthetic: boolean;
  created_at: string;
}

export interface MemoryJobItem {
  job_id: string;
  chunk_id: string;
  embedder_id: string;
  state: string;
  reason: string | null;
  synthetic: boolean;
}
