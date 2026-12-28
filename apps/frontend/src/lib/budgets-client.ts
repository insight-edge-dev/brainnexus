/**
 * Mission 47 (PROPOSED ADR-0079): the budgets of the Super Admin. A budget only limits. The backend decides about every order, says what is
 * left, and refuses more money without a named person. Nothing here orders anything.
 */
import type { ProviderMoneyLine, ProviderMoneyOut, ProviderPricesRemove, ProviderPricesSet, SpendingBudget, SpendingBudgetLoosen, SpendingBudgetPause, SpendingBudgetSet, SpendingBudgetsOut, SpendingBudgetValues, SpendingDecision, SpendingHistory, SpendingOtherDecision, SpendingOtherDecisions, SpendingPastPeriods, SpendingPeriodTotals, SpendingStopRelease, SpendingStopSet, SpendingSums } from "../contracts/generated";
import { formatUtc } from "./format";
import { intentKey, qs, seg } from "./multiclient-client";
import { sandboxGet, sandboxPost } from "./sandbox-client";
import { usdOf } from "./spending-client";

const BASE = "spending-budgets";
export type Scope = SpendingBudget["scope"];
export type Period = SpendingBudget["period"];
/** The periods in which everything is added up, whatever the budgets are. */
export type SumPeriod = SpendingPeriodTotals["period"];

export const budgetsApi = {
  get: () => sandboxGet<SpendingBudgetsOut>(BASE),
  history: (before?: number | null) => sandboxGet<SpendingHistory>(`${BASE}/history${qs({ before: before ?? null, limit: 20 })}`),
  periods: (seq: number) => sandboxGet<SpendingPastPeriods>(`${BASE}/${seq}/periods`),
  set: (body: SpendingBudgetSet) => sandboxPost<SpendingBudgetsOut>(BASE, body, intentKey("spending-budget")),
  pause: (seq: number, body: SpendingBudgetPause) => sandboxPost<SpendingBudgetsOut>(`${BASE}/${seq}/pause`, body, intentKey("spending-budget-pause")),
  resume: (seq: number, body: SpendingBudgetLoosen) => sandboxPost<SpendingBudgetsOut>(`${BASE}/${seq}/continue`, body, intentKey("spending-budget-continue")),
  remove: (seq: number, body: SpendingBudgetLoosen) => sandboxPost<SpendingBudgetsOut>(`${BASE}/${seq}/remove`, body, intentKey("spending-budget-remove")),
  stop: (body: SpendingStopSet) => sandboxPost<SpendingBudgetsOut>(`${BASE}/stop`, body, intentKey("spending-stop")),
  release: (body: SpendingStopRelease) => sandboxPost<SpendingBudgetsOut>(`${BASE}/release`, body, intentKey("spending-release")),
  decisions: () => sandboxGet<SpendingOtherDecisions>(`${BASE}/decisions`),
  providers: () => sandboxGet<ProviderMoneyOut>(`${BASE}/providers`),
  prices: (provider: string, body: ProviderPricesSet) => sandboxPost<ProviderMoneyOut>(`${BASE}/providers/${seg(provider)}/prices`, body, intentKey("provider-prices")),
  pricesRemove: (provider: string, body: ProviderPricesRemove) => sandboxPost<ProviderMoneyOut>(`${BASE}/providers/${seg(provider)}/prices/remove`, body, intentKey("provider-prices-remove")),
};

export const EACH: Record<Period, string> = { day: "each day", week: "each week", month: "each month", custom: "between two days", once: "as a whole" };
export const THIS: Record<SumPeriod, string> = { day: "Today", week: "This week", month: "This month" };
export const SCOPES: Record<Scope, string> = {
  global: "Everything together", provider: "One provider", client: "One client", brand: "One brand of a client", property: "One channel or page of a brand", automation: "One automation", task: "One single piece", workflow: "One kind of content",
};
export const GROUPS: ReadonlyArray<{ id: string; title: string; text: string; scopes: readonly Scope[] }> = [
  { id: "global", title: "Everything together", text: "All real AI content of this installation, tests included.", scopes: ["global"] },
  { id: "provider", title: "Providers", text: "What one provider may cost, for all clients and tests together.", scopes: ["provider"] },
  { id: "client", title: "Clients, brands, channels, automations and single pieces", text: "Beside these, a client still needs its own spending approval.", scopes: ["client", "brand", "property", "automation", "task"] },
  { id: "workflow", title: "Kinds of content", text: "What one kind of piece may cost, for all clients together.", scopes: ["workflow"] },
];
export const BUDGET_STATE: Record<SpendingBudget["state"], { label: string; tone: "ok" | "warn" | "bad" | "neutral" }> = {
  active: { label: "Active", tone: "ok" }, reached: { label: "Limit reached", tone: "bad" }, paused: { label: "Paused by a person", tone: "warn" }, over: { label: "End date passed", tone: "bad" }, planned: { label: "Begins later", tone: "neutral" },
};
export const CHANGE: Record<SpendingDecision["change"], string> = {
  set: "Set", raised: "Raised", lowered: "Lowered", changed: "Changed", paused: "Paused", continued: "Continued", removed: "Removed",
};

/** Ordered and not billed, unclear, and set aside for pieces being made: money that is not free any more but not a bill yet. */
export const reservedOf = (s: SpendingSums): number => s.reserved_microcredits + s.unclear_microcredits + s.held_microcredits;

/** When it begins again, or that it ends for good. `ends_at` is the first moment after its last day. */
export function renewalText(b: Pick<SpendingBudget, "starts_at" | "ends_at" | "period_end" | "state">): string {
  if (b.state === "planned") return `It begins on ${formatUtc(b.starts_at)} and ends on ${formatUtc(b.ends_at)}.`;
  if (!b.period_end) return "It counts until the piece is finished.";
  const again = `This period ends on ${formatUtc(b.period_end)}`;
  if (b.starts_at && b.state !== "over") return `It ends on ${formatUtc(b.ends_at)}. After that nothing is ordered in it until somebody sets it again or removes it.`;
  if (!b.ends_at) return `${again}; then it begins again by itself.`;
  if (b.state === "over") return `It ended on ${formatUtc(b.ends_at)}. Nothing is ordered in it until somebody sets it again or removes it.`;
  return `${again}. The budget itself ends on ${formatUtc(b.ends_at)}; after that nothing is ordered in it until somebody sets it again.`;
}

export function valuesText(v: SpendingBudgetValues | null): string {
  if (!v) return "no limit";
  return [usdOf(v.max_microcredits), v.per_piece_max_microcredits ? `at most ${usdOf(v.per_piece_max_microcredits)} for one piece` : null, v.per_video_max_microcredits ? `at most ${usdOf(v.per_video_max_microcredits)} for one video` : null, v.per_run_max_microcredits ? `at most ${usdOf(v.per_run_max_microcredits)} for one automatic run` : null, v.warn_percents.length ? `warnings at ${v.warn_percents.join(", ")} %` : "no warnings",
    v.starts_at ? `from ${formatUtc(v.starts_at)}` : null, v.ends_at ? `until ${formatUtc(v.ends_at)}` : null, v.paused ? "paused" : null].filter(Boolean).join(", ");
}

/** "50, 80" as numbers; null when something in it is no whole percentage from 1 to 99, or there are more than five. */
export function percentsOf(v: string): number[] | null {
  const parts = v.split(/[,; ]+/).filter(Boolean);
  const n = parts.map((x) => (/^\d{1,2}$/.test(x) ? Number(x) : 0));
  return n.length <= 5 && n.every((x) => x > 0) ? [...new Set(n)].sort((a, b) => a - b) : null;
}

type Wanted = { most: number; piece: number | null; video: number | null; run: number | null; starts: string | null; ends: string | null };
/** Does this let more money out than before? The database judges it again; here it only decides whether the person is asked for name and amount. */
export function isMore(old: SpendingBudget | undefined, w: Wanted): boolean {
  if (!old) return true;
  const end = (s: string | null) => (s ? s : "9999");
  const most = (now: number | null, before: number | null) => (now ?? Infinity) > (before ?? Infinity);
  return w.most > old.max_microcredits || most(w.piece, old.per_piece_max_microcredits) || most(w.video, old.per_video_max_microcredits) || most(w.run, old.per_run_max_microcredits)
    || end(w.ends) > end(lastDay(old)) || (!!w.starts && !!old.starts_at && w.starts > old.starts_at.slice(0, 10));
}

/** The last day of a budget as a date field shows it. */
export const lastDay = (b: Pick<SpendingBudget, "ends_at">): string | null => (b.ends_at ? new Date(new Date(b.ends_at).getTime() - 1000).toISOString().slice(0, 10) : null);

/** A price for one unit: up to six places after the point, and nought is a price too. Null: not an amount. */
export function priceOf(usd: string): number | null {
  const t = usd.trim().replace(",", ".");
  return /^\d{1,3}(\.\d{1,6})?$/.test(t) ? Math.round(Number(t) * 1_000_000) : null;
}

export const HEALTH: Record<ProviderMoneyLine["health"], { label: string; tone: "ok" | "warn" | "bad" | "neutral" }> = {
  ok: { label: "Works", tone: "ok" }, look: { label: "Look at it", tone: "warn" }, problem: { label: "Problem", tone: "bad" }, not_used: { label: "Not used yet", tone: "neutral" },
};
export const PRICE_STATE: Record<ProviderMoneyLine["price_state"], { label: string; tone: "ok" | "warn" | "bad" | "neutral" }> = {
  confirmed: { label: "Prices confirmed", tone: "ok" }, within: { label: "Changed, inside the limits", tone: "ok" }, waits: { label: "Changed, waits", tone: "warn" }, above: { label: "Price too high", tone: "bad" },
  unknown: { label: "New price", tone: "bad" }, cost: { label: "Cost more than expected", tone: "bad" }, none: { label: "No confirmed price", tone: "neutral" },
};
export const OTHER_CHANGE: Record<SpendingOtherDecision["change"], string> = {
  stopped: "Emergency stop", released: "Emergency stop ended", prices_set: "Most for each price set", prices_removed: "Most for each price removed",
};

export const BUDGETS_ERROR_TEXT: Record<string, string> = {
  SPENDING_BUDGET_CHANGED: "Somebody changed this budget meanwhile. Load the page again.",
  SPENDING_BUDGET_ABOVE_CEILING: "This is more than the approved limit of this installation.",
  SPENDING_BUDGET_INVALID: "These values are not possible.",
  CONFIRMATION_REQUIRED: "This was not confirmed exactly as asked.",
  REASON_REQUIRED: "Say in a few words why.",
  PLATFORM_ADMIN_REQUIRED: "Only the Super Admin sees and sets the budgets.",
};
