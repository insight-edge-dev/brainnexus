/**
 * Read-only client for lane H brand memory views (/sandbox/v1/memory/*). Local types (contracts/pending.ts) until the
 * generated contract carries them. There is no write, review, revoke, embed or apply function here.
 *
 * Trust display rule (memoryTrust): an item shows VERIFIED only when the backend says VERIFIED *and* its provenance
 * approval_state is APPROVED; model-origin items are never labelled verified financial knowledge.
 */
import type {
  MemoryDomain,
  MemoryFeedbackItem,
  MemoryJobItem,
  MemoryLearningItem,
  MemoryList,
  MemoryProposalItem,
  MemorySearchItem,
} from "../contracts/pending";
import { optionalGet, type Optional } from "./optional";

export type MemoryView = "feedback" | "learning" | "proposals" | "jobs";

function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined && v !== "") u.set(k, String(v));
  const s = u.toString();
  return s ? `?${s}` : "";
}

export interface MemorySearchQuery {
  q: string;
  k: number;
  domain: MemoryDomain | "";
  verified_only: boolean;
}

export const memoryApi = {
  search: (brandId: string, s: MemorySearchQuery): Promise<Optional<MemoryList<MemorySearchItem>>> =>
    optionalGet(`memory/search${qs({ q: s.q.trim(), k: s.k, domain: s.domain || null, verified_only: s.verified_only || null, brand_id: brandId })}`, "memory search"),
  feedback: (brandId: string) => optionalGet<MemoryList<MemoryFeedbackItem>>(`memory/feedback${qs({ brand_id: brandId })}`, "memory feedback"),
  learning: (brandId: string) => optionalGet<MemoryList<MemoryLearningItem>>(`memory/learning${qs({ brand_id: brandId })}`, "memory learning"),
  proposals: (brandId: string, tenantId?: string | null) => optionalGet<MemoryList<MemoryProposalItem>>(`memory/proposals${qs({ brand_id: brandId, tenant_id: tenantId ?? null })}`, "memory proposals"),
  jobs: (brandId: string) => optionalGet<MemoryList<MemoryJobItem>>(`memory/jobs${qs({ brand_id: brandId })}`, "memory embedding jobs"),
};

export function searchErrors(s: MemorySearchQuery): string[] {
  const e: string[] = [];
  const n = s.q.trim().length;
  if (n < 1) e.push("Query: required");
  if (n > 500) e.push("Query: at most 500 characters");
  if (!Number.isInteger(s.k) || s.k < 1 || s.k > 50) e.push("Results: a whole number from 1 to 50");
  return e;
}

export interface MemoryTrust {
  verification: "VERIFIED" | "UNVERIFIED";
  financialVerified: boolean;
  modelOrigin: boolean;
}

export function memoryTrust(i: Pick<MemorySearchItem, "verification" | "verified_financial_knowledge" | "domain" | "provenance">): MemoryTrust {
  const modelOrigin = i.provenance?.origin === "model";
  const verified = i.verification === "VERIFIED" && i.provenance?.approval_state === "APPROVED";
  return {
    verification: verified ? "VERIFIED" : "UNVERIFIED",
    financialVerified: verified && !modelOrigin && i.domain === "financial" && i.verified_financial_knowledge === true,
    modelOrigin,
  };
}
