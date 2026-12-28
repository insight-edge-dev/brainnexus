/** Mission 45: workflows, agents, abilities and tools as they really are (GET work-registry). */
import type { B6FRunResult, EngineBackIn, EngineResults, ResourceUse, RoleEvaluationIn, RoleExampleList, RoleJudgementIn, WorkAbility, WorkAgent, WorkFlow, WorkRegistry } from "../contracts/generated";
import type { Tone } from "./intelligence-use";
import { ldKey } from "./category-intel";
import { registerErrorText } from "./multiclient-client";
import { sandboxGet, sandboxPost } from "./sandbox-client";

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

/** A good and a bad example of every role, and what a named person said about them. */
export const roleExamples = (brand: string, tenant?: string | null) => sandboxGet<RoleExampleList>(`work-registry/examples?${new URLSearchParams({ brand_id: brand, ...(tenant ? { tenant_id: tenant } : {}) })}`);
export const recordJudgement = (role: string, b: RoleJudgementIn) => sandboxPost<RoleExampleList>(`work-registry/examples/${encodeURIComponent(role)}/judgement`, b, ldKey("role-judgement"));
/** Feedback of the team about the work of a role: for a brand (also about one run), a client or the platform. */
export const recordEvaluation = (role: string, b: RoleEvaluationIn) => sandboxPost<RoleExampleList>(`work-registry/examples/${encodeURIComponent(role)}/evaluation`, b, ldKey("role-evaluation"));
registerErrorText({
  WORDING_CHANGED: "The examples of this role were changed since you opened this page. Read them again, then say it.",
  NOT_INDEPENDENT: "Only somebody who made neither the role nor its examples can judge them.",
  VERDICT_UNCLEAR: "A role whose examples are not agreed with cannot fit without a change.",
});

export const engineResults = (brand: string, tenant?: string | null) => sandboxGet<EngineResults>(`work-registry/engines?${new URLSearchParams({ brand_id: brand, ...(tenant ? { tenant_id: tenant } : {}) })}`);
export const WORK_OF_ENGINE: Record<string, string> = { text: "Text", structured: "Text", reasoning: "Text", embedding: "Search by meaning", image: "Picture", speech: "Voice", video: "Video" };

export type Hours = 24 | 168 | 720;
export const resourceUse = (brand: string, hours: Hours, tenant?: string | null) => sandboxGet<ResourceUse>(`work-registry/resources?${new URLSearchParams({ brand_id: brand, hours: String(hours), ...(tenant ? { tenant_id: tenant } : {}) })}`);
/** Nothing measured is said, never shown as zero. */
export const processorText = (ms: number | null | undefined) => (ms == null ? "not measured" : ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`);
export const memoryText = (mb: number | null | undefined) => (mb == null ? "not measured" : mb < 1024 ? `${Math.round(mb)} MB` : `${(mb / 1024).toFixed(1)} GB`);

/** The monitoring run reads the stored orders itself and puts the cheaper engine forward; another person decides. */
export const askForEngine = (brand: string) => sandboxPost<B6FRunResult>("monitoring/runs", { brand_id: brand, from_records: true }, ldKey("engine"));
export const engineBack = (b: EngineBackIn) => sandboxPost<EngineResults>("work-registry/engines/back", b, ldKey("engine-back"));
