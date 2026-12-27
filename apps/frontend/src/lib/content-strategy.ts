/** Content strategy of a brand (Mission 44, D-11): typed calls and the pure rules of the form. The backend decides everything. */
import type { ContractRecords, DayPlans, PlanScenarios, PlanStep, Priorities, PriorityQuestions, ReleaseState, Strategy, StrategyOverview, StrategyProposal, StrategyRows, StrategyVersion } from "../contracts/generated";
import { qs } from "./category-intel";
import { sandboxGet, sandboxPost, sandboxPut } from "./sandbox-client";

const at = (id: string, what: string) => `content-strategy/${encodeURIComponent(id)}/${what}`;
export type Where = { brand_id: string; tenant_id: string | null };

export const strategyApi = {
  overview: (w: Where) => sandboxGet<StrategyOverview>(`content-strategy${qs(w)}`),
  proposal: (w: Where) => sandboxGet<StrategyProposal>(`content-strategy/proposal${qs(w)}`),
  save: (w: Where, body: { strategy: Strategy; valid_from: string | null; valid_to: string | null; from_proposal: boolean }) =>
    sandboxPut<StrategyVersion>("content-strategy/draft", { ...w, ...body }),
  submit: (w: Where, id: string, key: string) => sandboxPost<StrategyVersion>(at(id, "submit"), w, key),
  decide: (w: Where, id: string, approve: boolean, note: string | null, key: string) => sandboxPost<StrategyVersion>(at(id, "decision"), { ...w, approve, note }, key),
  withdraw: (w: Where, id: string, key: string) => sandboxPost<StrategyVersion>(at(id, "withdraw"), w, key),
  priorities: () => sandboxGet<Priorities>("platform/priorities"),
  ownPriorities: (tenant: string | null) => sandboxGet<Priorities>(`content-strategy/priorities${qs({ tenant_id: tenant })}`),
  mark: (w: Where, body: { ref: string; done: boolean; evidence: string; result: number | null }, key: string) => sandboxPost<PlanStep>("content-strategy/steps", { ...w, ...body }, key),
  questions: (tenant: string | null) => sandboxGet<PriorityQuestions>(`content-strategy/questions${qs({ tenant_id: tenant })}`),
  ask: (tenant: string | null, body: { first: string; second: string; question: string; evidence: string }, key: string) => sandboxPost<PriorityQuestions>("content-strategy/questions", { tenant_id: tenant, ...body }, key),
  endQuestion: (tenant: string | null, id: string, outcome: "first" | "second" | "both" | "withdrawn", reason: string, key: string) => sandboxPost<PriorityQuestions>(`content-strategy/questions/${encodeURIComponent(id)}/end`, { tenant_id: tenant, outcome, reason }, key),
  days: (w: Where) => sandboxGet<DayPlans>(`content-strategy/days${qs(w)}`),
  keepDay: (w: Where, key: string) => sandboxPost<DayPlans>("content-strategy/days", w, key),
  scenarios: (w: Where) => sandboxGet<PlanScenarios>(`content-strategy/scenarios${qs(w)}`),
  keepForecast: (w: Where, strategy_id: string, way: "as_planned" | "as_measured" | "later", reason: string, key: string) => sandboxPost<PlanScenarios>("content-strategy/forecasts", { ...w, strategy_id, way, reason }, key),
  all: () => sandboxGet<StrategyRows>("platform/content-strategies"),
  release: () => sandboxGet<ReleaseState>("platform/release"),
  records: (contract: string, tenant: string) => sandboxGet<ContractRecords>(`contract-records/${encodeURIComponent(contract)}${qs({ tenant_id: tenant, limit: 10 })}`),
};

export const FORMATS = {
  whatsapp_text: "WhatsApp text",
  whatsapp_image: "WhatsApp picture",
  whatsapp_carousel: "WhatsApp picture series",
  youtube_short: "Short video",
  youtube_longform: "Long video",
  presenter_video: "Presenter video",
  static_graphic: "Picture post",
  carousel: "Picture series",
} as const;
export const PLATFORMS = ["youtube", "whatsapp", "instagram", "facebook", "linkedin", "x", "telegram", "website"] as const;
export const METRICS = ["views", "impressions", "reach", "likes", "comments", "shares", "saves", "clicks", "subscribers_gained", "watch_time_minutes", "average_view_duration", "engagement_rate", "click_through_rate", "reactions", "replies"] as const;
export const STATUS_TEXT = { DRAFT: "Draft", SUBMITTED: "Waits for approval", APPROVED: "Approved", REJECTED: "Refused", WITHDRAWN: "Withdrawn" } as const;

export type Draft = Required<Strategy>;
export const EMPTY: Draft = { goals: [], audience: "", pillars: [{ name: "", share: 100, words: [] }], channels: [{ platform: "youtube", formats: ["youtube_short"], posts_per_week: 3 }], tone: [], languages: ["en"], avoid: [], kpis: [], steps: [], assumptions: [], branded_share: null };

export const fromStrategy = (s: Partial<Strategy>): Draft => ({ ...EMPTY, ...s, tone: s.tone ?? [], avoid: s.avoid ?? [], kpis: s.kpis ?? [], steps: s.steps ?? [], assumptions: s.assumptions ?? [], branded_share: s.branded_share ?? null });

export const lines = (t: string) => t.split("\n").map((x) => x.trim()).filter(Boolean);

/** What the backend would refuse, said before it is sent. */
export function strategyErrors(d: Draft, from: string, to: string): string[] {
  const e: string[] = [];
  if (!d.goals.length) e.push("Write at least one goal.");
  if (d.audience.trim().length < 3) e.push("Describe the audience.");
  if (d.pillars.some((p) => p.name.trim().length < 2)) e.push("Every subject needs a name.");
  const sum = d.pillars.reduce((n, p) => n + (Number(p.share) || 0), 0);
  if (sum !== 100) e.push(`The shares of the subjects add up to ${sum} percent instead of 100.`);
  if (!d.channels.length || d.channels.some((c) => !c.formats.length)) e.push("Every platform needs at least one format.");
  if (new Set(d.channels.map((c) => c.platform)).size !== d.channels.length) e.push("A platform is named twice.");
  if (new Set(d.kpis.map((k) => k.metric)).size !== d.kpis.length) e.push("A number is named twice.");
  if (!d.languages.length) e.push("Choose at least one language.");
  d.steps.forEach((s, i) => {
    const what = [s.title.trim().length < 3 && "what is done", !d.goals.includes(s.goal) && "its goal", !s.owner && "who does it", !s.due && "a day"].filter(Boolean);
    if (what.length) e.push(`Step ${i + 1} still needs ${what.join(", ")}.`);
    if (s.due && ((from && s.due < from) || (to && s.due > to))) e.push(`Step ${i + 1} is due outside the days of this version.`);
  });
  d.steps.forEach((s, i) => {
    const first = (s.after ?? []).map((t) => d.steps.find((x) => x.title === t)).find((x) => x?.due && s.due && x.due > s.due);
    if (first) e.push(`Step ${i + 1} is due before “${first.title}”, which it waits for.`);
  });
  if (new Set(d.steps.map((s) => s.title.trim().toLowerCase())).size !== d.steps.length) e.push("Two steps have the same name.");
  if (from && to && to < from) e.push("The last day lies before the first day.");
  return e;
}
