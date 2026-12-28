/** Mission 47 (PROPOSED ADR-0079): answers of spending-budgets. Invented clients, people and amounts. */
import type { ProviderMoneyLine, ProviderMoneyOut, SpendingBudget, SpendingBudgetsOut, SpendingDecision, SpendingPeriodTotals } from "../../src/contracts/generated";

export const T = "2026-12-28T10:00:00.000Z";
const none = { spent_microcredits: 0, reserved_microcredits: 0, unclear_microcredits: 0, held_microcredits: 0 };
const ENDS = { day: ["2026-12-28T00:00:00.000Z", "2026-12-29T00:00:00.000Z"], week: ["2026-12-28T00:00:00.000Z", "2027-01-04T00:00:00.000Z"], month: ["2026-12-01T00:00:00.000Z", "2027-01-01T00:00:00.000Z"] } as const;

export const totals = (period: "day" | "week" | "month", over: Partial<SpendingPeriodTotals> = {}): SpendingPeriodTotals => ({
  period, period_start: ENDS[period][0], period_end: ENDS[period][1], ...none,
  providers: [["openai", "OpenAI"], ["elevenlabs", "ElevenLabs"], ["heygen", "HeyGen"], ["cloudinary", "Cloudinary"]].map(([id, name]) => ({ id, name, ...none })), clients: [], workflows: [], tests: none, ...over,
});

export const budget = (over: Partial<SpendingBudget> = {}): SpendingBudget => ({
  seq: 7, version: 1, scope: "global", label: "Everything together", provider_id: null, client_id: null, client_brand_id: null, client_property_id: null, automation_id: null, workflow_kind: null, task_id: null, period: "month",
  max_microcredits: 20_000_000, per_piece_max_microcredits: 2_000_000, per_video_max_microcredits: null, per_run_max_microcredits: null, starts_at: null, warn_percents: [50, 80], ends_at: null, paused: false, state: "active", period_start: ENDS.month[0], period_end: ENDS.month[1],
  ...none, spent_microcredits: 6_000_000, held_microcredits: 1_500_000, left_microcredits: 12_500_000, used_percent: 30, human_name: "Olga Owner", reason: "the plan for this month", created_at: T, ...over,
});

export const decision = (over: Partial<SpendingDecision> = {}): SpendingDecision => ({
  seq: 7, label: "Everything together", scope: "global", period: "month", version: 1, change: "set", more_money: true, human_name: "Olga Owner", reason: "the plan for this month", created_at: T, before: null,
  after: { max_microcredits: 20_000_000, per_piece_max_microcredits: 2_000_000, per_video_max_microcredits: null, per_run_max_microcredits: null, warn_percents: [50, 80], starts_at: null, ends_at: null, paused: false }, ...over,
});

export const page = (over: Partial<SpendingBudgetsOut> = {}): SpendingBudgetsOut => ({
  now: T, totals: [totals("day"), totals("week"), totals("month")], server: false, stops: [], budgets: [], not_set: ["Everything together", "OpenAI", "ElevenLabs", "HeyGen", "Cloudinary"], waiting: [],
  ceilings: { openai_microcredits: 10_000_000, elevenlabs_microcredits: 10_000_000, heygen_microcredits: 10_000_000, total_microcredits: 40_000_000 },
  options: {
    clients: [{ client_id: "fx-client-a", name: "Fixture Client A", brands: [{ brand_id: "fx-brand-a", name: "Fixture Brand A", automations: [{ automation_id: "fx-auto-1", name: "Weekly picture" }], properties: [{ property_id: "fx-page-a", name: "Fixture channel" }], pieces: [{ task_id: "fx-piece-1", name: "Short videos, 28 Dec 2026" }] }] }],
    workflows: [{ id: "shorts", name: "Short videos" }, { id: "static", name: "Pictures" }], providers: [{ id: "openai", name: "OpenAI" }, { id: "elevenlabs", name: "ElevenLabs" }, { id: "heygen", name: "HeyGen" }, { id: "cloudinary", name: "Cloudinary" }],
  },
  may_raise: true, why_not: null, code_needed: true, command: "./dev.sh paid-starts code --client platform-operator --person fx-admin", ...over,
});

/** Invented prices. */
export const line = (over: Partial<ProviderMoneyLine> = {}): ProviderMoneyLine => ({
  provider_id: "openai", name: "OpenAI", approved_microcredits: 10_000_000, ever_microcredits: 1_200_000, budgets: [], renews_at: null, usage: [], wallet: null, price_state: "confirmed", price_words: "These are the prices that were confirmed.",
  price_page: "https://openai.com/api/pricing/", prices_since: T, prices: [{ model_id: "fx-words-1", name: "made, one 1,000 tokens", microcredits: 9000, before_microcredits: null, most_microcredits: null, version: "2026-12" }], prices_not_confirmed: 0,
  ceilings_version: 0, tolerance_percent: null, ceilings_by: null, ceilings_at: null, health: "not_used", health_notes: [], stopped: false, may_order: true, why_not: [], unclear: [], ...over,
});

export const money = (providers: ProviderMoneyLine[] = [line()], over: Partial<ProviderMoneyOut> = {}): ProviderMoneyOut => ({
  now: T, automatic: false, stopped: null, providers, source_note: "The prices come from the price list of this installation. A person compared it with the pages of the providers.", ...over,
});
