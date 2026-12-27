/** Mission 45: workflows, agents, abilities and tools as they really are (GET work-registry). */
import type { EngineResults, WorkAbility, WorkAgent, WorkFlow, WorkRegistry } from "../contracts/generated";
import type { Tone } from "./intelligence-use";
import { sandboxGet } from "./sandbox-client";

export const workRegistry = (brand: string, tenant?: string | null) => sandboxGet<WorkRegistry>(`work-registry?${new URLSearchParams({ brand_id: brand, ...(tenant ? { tenant_id: tenant } : {}) })}`);

export type Kind = "workflows" | "agents" | "abilities" | "tools";
export type Part = WorkFlow | WorkAgent | WorkAbility;
export const STATE_TONE: Record<Part["state"], Tone> = { works: "ok", proposal: "warn", stopped: "warn", out_of_scope: "idle", not_built: "bad" };

/** What the filters leave: every word of the search has to be in the name or the department. */
export function pick<T extends { name: string; state: string; department?: string }>(items: T[], search: string, state: string): T[] {
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  return items.filter((x) => (!state || x.state === state) && words.every((w) => `${x.name} ${x.department ?? ""}`.toLowerCase().includes(w)));
}

/** Names for ids; an id without a name is left out rather than shown as a code. */
export function names(ids: string[], items: { id: string; name: string }[]): string[] {
  const by = new Map(items.map((x) => [x.id, x.name]));
  return ids.map((i) => by.get(i)).filter((x): x is string => !!x);
}

export const engineResults = (brand: string, tenant?: string | null) => sandboxGet<EngineResults>(`work-registry/engines?${new URLSearchParams({ brand_id: brand, ...(tenant ? { tenant_id: tenant } : {}) })}`);
export const WORK_OF_ENGINE: Record<string, string> = { text: "Text", structured: "Text", reasoning: "Text", embedding: "Search by meaning", image: "Picture", speech: "Voice", video: "Video" };
