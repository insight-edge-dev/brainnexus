/**
 * Mission 47 (PROPOSED ADR-0079): the budgets of the Super Admin. A budget only limits. The backend decides about every order, says what is
 * left, and refuses more money without a named person. Nothing here orders anything.
 */
import type { SpendingBudget, SpendingBudgetLoosen, SpendingBudgetPause, SpendingBudgetSet, SpendingBudgetsOut, SpendingBudgetValues, SpendingDecision, SpendingHistory, SpendingPastPeriods, SpendingSums } from "../contracts/generated";
import { formatUtc } from "./format";
import { intentKey, qs } from "./multiclient-client";
import { sandboxGet, sandboxPost } from "./sandbox-client";
import { usdOf } from "./spending-client";

const BASE = "spending-budgets";
export type Scope = SpendingBudget["scope"];
export type Period = SpendingBudget["period"];

export const budgetsApi = {
  get: () => sandboxGet<SpendingBudgetsOut>(BASE),
  history: (before?: number | null) => sandboxGet<SpendingHistory>(`${BASE}/history${qs({ before: before ?? null, limit: 20 })}`),
  periods: (seq: number) => sandboxGet<SpendingPastPeriods>(`${BASE}/${seq}/periods`),
  set: (body: SpendingBudgetSet) => sandboxPost<SpendingBudgetsOut>(BASE, body, intentKey("spending-budget")),
  pause: (seq: number, body: SpendingBudgetPause) => sandboxPost<SpendingBudgetsOut>(`${BASE}/${seq}/pause`, body, intentKey("spending-budget-pause")),
  resume: (seq: number, body: SpendingBudgetLoosen) => sandboxPost<SpendingBudgetsOut>(`${BASE}/${seq}/continue`, body, intentKey("spending-budget-continue")),
  remove: (seq: number, body: SpendingBudgetLoosen) => sandboxPost<SpendingBudgetsOut>(`${BASE}/${seq}/remove`, body, intentKey("spending-budget-remove")),
};

export const EACH: Record<Period, string> = { day: "each day", week: "each week", month: "each month" };
export const THIS: Record<Period, string> = { day: "Today", week: "This week", month: "This month" };
export const SCOPES: Record<Scope, string> = {
  global: "Everything together", provider: "One provider", client: "One client", brand: "One brand of a client", automation: "One automation", workflow: "One kind of content",
};
export const GROUPS: ReadonlyArray<{ id: string; title: string; text: string; scopes: readonly Scope[] }> = [
  { id: "global", title: "Everything together", text: "All real AI content of this installation, tests included.", scopes: ["global"] },
  { id: "provider", title: "Providers", text: "What one provider may cost, for all clients and tests together.", scopes: ["provider"] },
  { id: "client", title: "Clients, brands and automations", text: "Beside these, a client still needs its own spending approval.", scopes: ["client", "brand", "automation"] },
  { id: "workflow", title: "Kinds of content", text: "What one kind of piece may cost, for all clients together.", scopes: ["workflow"] },
];
export const BUDGET_STATE: Record<SpendingBudget["state"], { label: string; tone: "ok" | "warn" | "bad" | "neutral" }> = {
  active: { label: "Active", tone: "ok" }, reached: { label: "Limit reached", tone: "bad" }, paused: { label: "Paused by a person", tone: "warn" }, over: { label: "End date passed", tone: "bad" },
};
export const CHANGE: Record<SpendingDecision["change"], string> = {
  set: "Set", raised: "Raised", lowered: "Lowered", changed: "Changed", paused: "Paused", continued: "Continued", removed: "Removed",
};

/** Ordered and not billed, unclear, and set aside for pieces being made: money that is not free any more but not a bill yet. */
export const reservedOf = (s: SpendingSums): number => s.reserved_microcredits + s.unclear_microcredits + s.held_microcredits;

/** When it begins again, or that it ends for good. `ends_at` is the first moment after its last day. */
export function renewalText(b: Pick<SpendingBudget, "ends_at" | "period_end" | "state">): string {
  const again = `This period ends on ${formatUtc(b.period_end)}`;
  if (!b.ends_at) return `${again}; then it begins again by itself.`;
  if (b.state === "over") return `It ended on ${formatUtc(b.ends_at)}. Nothing is ordered in it until somebody sets it again or removes it.`;
  return `${again}. The budget itself ends on ${formatUtc(b.ends_at)}; after that nothing is ordered in it until somebody sets it again.`;
}

export function valuesText(v: SpendingBudgetValues | null): string {
  if (!v) return "no limit";
  return [usdOf(v.max_microcredits), v.per_piece_max_microcredits ? `at most ${usdOf(v.per_piece_max_microcredits)} for one piece` : null, v.warn_percents.length ? `warnings at ${v.warn_percents.join(", ")} %` : "no warnings",
    v.ends_at ? `until ${formatUtc(v.ends_at)}` : null, v.paused ? "paused" : null].filter(Boolean).join(", ");
}

/** "50, 80" as numbers; null when something in it is no whole percentage from 1 to 99, or there are more than five. */
export function percentsOf(v: string): number[] | null {
  const parts = v.split(/[,; ]+/).filter(Boolean);
  const n = parts.map((x) => (/^\d{1,2}$/.test(x) ? Number(x) : 0));
  return n.length <= 5 && n.every((x) => x > 0) ? [...new Set(n)].sort((a, b) => a - b) : null;
}

type Wanted = { most: number; piece: number | null; ends: string | null };
/** Does this let more money out than before? The database judges it again; here it only decides whether the person is asked for name and amount. */
export function isMore(old: SpendingBudget | undefined, w: Wanted): boolean {
  if (!old) return true;
  const end = (s: string | null) => (s ? s : "9999");
  return w.most > old.max_microcredits || (w.piece ?? Infinity) > (old.per_piece_max_microcredits ?? Infinity) || end(w.ends) > end(lastDay(old));
}

/** The last day of a budget as a date field shows it. */
export const lastDay = (b: Pick<SpendingBudget, "ends_at">): string | null => (b.ends_at ? new Date(new Date(b.ends_at).getTime() - 1000).toISOString().slice(0, 10) : null);

export const BUDGETS_ERROR_TEXT: Record<string, string> = {
  SPENDING_BUDGET_CHANGED: "Somebody changed this budget meanwhile. Load the page again.",
  SPENDING_BUDGET_ABOVE_CEILING: "This is more than the approved limit of this installation.",
  SPENDING_BUDGET_INVALID: "These values are not possible.",
  CONFIRMATION_REQUIRED: "This was not confirmed exactly as asked.",
  REASON_REQUIRED: "Say in a few words why.",
  PLATFORM_ADMIN_REQUIRED: "Only the Super Admin sees and sets the budgets.",
};
