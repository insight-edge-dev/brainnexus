/**
 * Mission 38 (PROPOSED beyond RC4; sandbox, pre-T00): pure checks for the Automation Studio settings (content
 * instructions, language/audience, creative profile, provider preferences, budget limits, approval requirements) and
 * the account picker's eligibility rule. They mirror the backend so the form can explain a problem before sending;
 * the backend re-validates everything (extra=forbid, budgets, mandatory approval) and is authoritative.
 */
import { APPROVAL_STAGES, LANGUAGE_TAG, MANDATORY_APPROVAL_STAGE, type AccountRow, type DefSettings, type ProviderPreferences } from "./multiclient-client";

export const MAX_INSTRUCTIONS = 2000;
export const MAX_BUDGET = 50_000_000;

/** Paid provider execution is OFF in this build: every preference compiles to the mock provider. */
export const PAID_EXECUTION_OFF = true;

export function effectiveProvider(pref: string | null | undefined): "mock" {
  void pref;
  return "mock";
}

/** True when a preference names a real provider that is held (it still runs on mock). */
export function prefersReal(p: ProviderPreferences | null | undefined): boolean {
  return !!p && ((p.script !== undefined && p.script !== "mock") || (p.presenter !== undefined && p.presenter !== "mock"));
}

/** Which platforms can carry a content format (null = any planning-enabled platform). */
export function eligiblePlatformsFor(format: string | null | undefined): string[] | null {
  if (!format) return null;
  if (format.startsWith("whatsapp")) return ["whatsapp"];
  if (format.startsWith("youtube")) return ["youtube"];
  return null;
}

/** Why an account cannot be targeted by this automation, or null when it can. */
export function accountIneligible(a: AccountRow, brandId: string, format: string | null | undefined): string | null {
  if (a.brand_id !== brandId) return "belongs to another brand";
  if (a.status === "disabled" || a.status === "archived") return `account is ${a.status}`;
  if (a.platform_state !== "ENABLED_PLANNING") return "platform is disabled by the client scope";
  const allowed = eligiblePlatformsFor(format);
  if (allowed && !allowed.includes(a.platform)) return `${format} content cannot go to ${a.platform}`;
  return null;
}

function isInt(n: unknown): n is number {
  return typeof n === "number" && Number.isInteger(n);
}

/** Client-side problems with the settings (empty list = nothing found here; the backend still decides). */
export function settingsErrors(s: DefSettings, opts: { spendLimit?: number | null } = {}): string[] {
  const e: string[] = [];
  if ((s.content_instructions ?? "").length > MAX_INSTRUCTIONS) e.push(`Content instructions: at most ${MAX_INSTRUCTIONS} characters`);
  if (s.language !== undefined && s.language !== "" && !LANGUAGE_TAG.test(s.language)) e.push("Language: a language tag such as en, hi or en-IN");
  if ((s.audience ?? "").length > 500) e.push("Audience: at most 500 characters");
  if ((s.creative_profile_id ?? "").length > 120) e.push("Creative profile: at most 120 characters");
  if (s.topic_hint && s.topic_hint.trim().length < 3) e.push("Topic hint: at least 3 characters");
  if (!isInt(s.budget_microcredits) || s.budget_microcredits < 0 || s.budget_microcredits > MAX_BUDGET) e.push(`Per-run budget: a whole number from 0 to ${MAX_BUDGET.toLocaleString("en-US")} µcr`);
  const m = s.monthly_budget_microcredits;
  if (m !== undefined && m !== null) {
    if (!isInt(m) || m < 0 || m > MAX_BUDGET) e.push(`Monthly budget: a whole number from 0 to ${MAX_BUDGET.toLocaleString("en-US")} µcr`);
    else if (isInt(s.budget_microcredits) && m < s.budget_microcredits) e.push("Monthly budget: cannot be below the per-run budget");
  }
  if (typeof opts.spendLimit === "number" && isInt(s.budget_microcredits) && s.budget_microcredits > opts.spendLimit) e.push("Per-run budget: above the client's monthly spending limit");
  const ar = s.approval_requirements;
  if (ar) {
    if (ar.stages && !ar.stages.includes(MANDATORY_APPROVAL_STAGE)) e.push("Approval: the content approval stage is mandatory");
    if (ar.stages && ar.stages.some((x) => !(APPROVAL_STAGES as readonly string[]).includes(x))) e.push("Approval: unknown stage");
    if (ar.min_approvers !== undefined && (!isInt(ar.min_approvers) || ar.min_approvers < 1 || ar.min_approvers > 5)) e.push("Approval: 1 to 5 independent approvers");
  }
  if ((s.account_ids ?? []).length > 50) e.push("Accounts: at most 50");
  return e;
}

/** Drops empty optional values so a save never adds a key the user did not set. */
export function cleanSettings(s: DefSettings): DefSettings {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(s)) {
    if (v === undefined || v === null || v === "") continue;
    if (k === "provider_preferences" && typeof v === "object" && v && Object.keys(v).length === 0) continue;
    out[k] = v;
  }
  return out as unknown as DefSettings;
}
