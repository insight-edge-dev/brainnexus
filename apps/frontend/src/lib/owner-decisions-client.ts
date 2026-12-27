/** Mission 44 (beyond RC4; sandbox, pre-T00): the owner decision register and, where it exists, the development test. */
import type { InheritedDecisionItem, InheritedDecisionList, OwnerDecisionIn, OwnerDecisionItem, OwnerDecisionList } from "../contracts/generated";
import { platformApi, qs, seg } from "./multiclient-client";
import { absentReason } from "./optional";
import { sandboxGet, sandboxPost } from "./sandbox-client";

/** GET platform/provider-selections/test-mode (ADR-0072, PROPOSED). Read only here. */
export interface TestMode {
  mode: "none" | "development" | "staging";
  ready: boolean;
  available_here: boolean;
  closed_because?: string | null;
  providers: { provider_id: string; ready: boolean; reasons: { code: string; message: string }[]; limit_microcredits: number; spent_microcredits: number; reserved_microcredits: number; remaining_microcredits: number; expires_at?: string | null; authorized_by?: string | null }[];
  total_limit_microcredits: number;
  total_spent_microcredits: number;
  total_reserved_microcredits: number;
  total_remaining_microcredits: number;
  stopped?: { code: string; reason: string; provider_id?: string | null; detail: string; stopped_at: string } | null;
}

/**
 * null = this version has no development test at all, which is not an error. The money is that of the whole installation;
 * only whether a client may be used for tests differs, so the first client that is open for tests speaks for it.
 */
export async function readTestMode(
  clients: () => Promise<string[]> = async () => (await platformApi.clients({ limit: 50 })).items.filter((c) => c.status === "active").map((c) => c.tenant_id),
  read: (tenant: string) => Promise<TestMode> = (t) => sandboxGet<TestMode>(`platform/provider-selections/test-mode${qs({ tenant_id: t })}`),
): Promise<{ status: TestMode | null }> {
  let first: TestMode | null = null;
  try {
    for (const t of (await clients()).slice(0, 8)) {
      const s = await read(t);
      if (s.available_here) return { status: s };
      first ??= s;
    }
  } catch (e) {
    if (!absentReason(e, "test mode")) throw e;
  }
  return { status: first };
}

export const decisionsApi = {
  list: () => sandboxGet<OwnerDecisionList>("platform/decisions"),
  inherited: () => sandboxGet<InheritedDecisionList>("platform/decisions/inherited"),
  recordInherited: (id: string, body: OwnerDecisionIn, key: string) => sandboxPost<InheritedDecisionItem>(`platform/decisions/inherited/${seg(id)}`, body, key),
  record: (id: string, body: OwnerDecisionIn, key: string) => sandboxPost<OwnerDecisionItem>(`platform/decisions/${seg(id)}`, body, key),
};

export const OUTCOME_TEXT: Record<OwnerDecisionIn["outcome"], string> = {
  recommendation: "Follows the recommendation",
  other: "Decided differently",
  later: "Decide later",
};

/** "Decide later" is recorded, but the question stays open. */
export const isOpen = (i: Pick<OwnerDecisionItem, "decision" | "recordable">): boolean => i.recordable && (!i.decision || i.decision.outcome === "later");

/** Never answered first, then what was put off (the newest first), then what is typed in a terminal. */
export const openFirst = (items: OwnerDecisionItem[]): OwnerDecisionItem[] => [
  ...items.filter((i) => isOpen(i) && !i.decision),
  ...newest(items.filter((i) => isOpen(i) && i.decision)),
  ...items.filter((i) => !i.recordable),
];

export const decidedNewest = (items: OwnerDecisionItem[]): OwnerDecisionItem[] => newest(items.filter((i) => i.recordable && !isOpen(i)));

const newest = (items: OwnerDecisionItem[]) => [...items].sort((a, b) => (b.decision?.decided_at ?? "").localeCompare(a.decision?.decided_at ?? ""));
