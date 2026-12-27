"use client";

/**
 * The money real orders cost, from their own records, on the older pages that count practice figures (Mission 45).
 * Only a Super Admin asks the server for it, and the server refuses everybody else. "Nothing spent" is said only when the
 * records say so: a sum that could not be read, or one with an unknown amount in it, is never shown as zero.
 */
import Link from "next/link";
import { useCallback } from "react";
import type { CostReport, CostSum } from "../../../contracts/generated";
import { commercialApi, money } from "../../../lib/commercial-client";
import { formatInt } from "../../../lib/format";
import type { ApiMode } from "../../../lib/mode";
import { portalKind } from "../../../lib/portal";
import { providerName } from "../../../lib/studio-client";
import { useSandbox } from "../../../lib/use-sandbox";
import { useShellStatus } from "../../shell/ShellStatus";
import { KpiCard, Notice } from "../../ui/primitives";
import { Card, DataTable } from "./kit";
import { RealFigures } from "./RealFigures";

const DAYS = 366;
const day = (back: number) => new Date(Date.now() + 5.5 * 3600_000 - back * 86400_000).toISOString().slice(0, 10);

export interface Stored {
  state: "elsewhere" | "loading" | "error" | "ok";
  report: CostReport | null;
  message: string | null;
  refresh: () => void;
}

export function useStoredSpend(mode: ApiMode): Stored {
  const { portal } = useShellStatus();
  const mine = portalKind(portal.status === "ok" ? portal.data : null) === "super_admin";
  const load = useCallback(
    (): Promise<CostReport | null> => (mine ? commercialApi.costs({ group: "provider", start: day(DAYS - 1), end: day(0), client: null, provider: null }) : Promise.resolve(null)),
    [mine],
  );
  const { state, refresh } = useSandbox<CostReport | null>(mode, load);
  const at = mode === "connected-sandbox" && portal.status === "loading" ? "loading" : !mine ? "elsewhere" : state.status === "error" ? "error" : state.data ? "ok" : "loading";
  return { state: at, report: at === "ok" ? state.data : null, message: state.error?.message ?? null, refresh };
}

const known = (s: CostSum) => Object.values(s.classes).reduce((n, c) => n + (c?.usd_micro ?? 0), 0);
/** The records themselves say that nothing was spent. */
export const nothingSpent = (s: Stored) => s.report !== null && (s.report.totals.real_orders === 0 || s.report.totals.total_usd_micro === 0);

function amount(s: CostSum): string {
  if (!s.real_orders) return money("USD", 0);
  return s.total_usd_micro !== null ? money("USD", s.total_usd_micro) : `at least ${money("USD", known(s))}`;
}

const count = (s: CostSum, k: string) => s.classes[k]?.orders ?? 0;

export function StoredSpendKpi({ s, label, testId }: { s: Stored; label: string; testId: string }) {
  const t = s.report?.totals;
  const [value, note] = t
    ? [amount(t), t.real_orders ? `${formatInt(t.real_orders)} real orders in 12 months, ${formatInt(count(t, "estimated"))} of them estimated${count(t, "unknown") ? `, ${formatInt(count(t, "unknown"))} without a known amount` : ""}` : "No real order in 12 months"]
    : s.state === "error"
      ? ["Could not be read", "This does not mean that nothing was spent"]
      : s.state === "loading"
        ? ["Loading…", "From the records of the orders"]
        : ["Not on this page", "This page holds practice figures only"];
  return <KpiCard label={label} value={<span data-state={t ? (nothingSpent(s) ? "ZERO" : "NONZERO") : "UNKNOWN"} data-testid={`${testId}-value`}>{value}</span>} note={note} icon="spend" tone={t && nothingSpent(s) ? "green" : "amber"} testId={testId} />;
}

/** The same figure within a sentence. */
export function Spent({ s }: { s: Stored }) {
  return <>{s.report ? (nothingSpent(s) ? "nothing" : amount(s.report.totals)) : s.state === "loading" ? "…" : "could not be read"}</>;
}

export function StoredSpend({ s }: { s: Stored }) {
  if (s.state === "elsewhere") return <RealFigures what="usage" />;
  if (s.state === "error")
    return (
      <Notice tone="bad">
        <span data-testid="stored-spend-error">
          What was really spent could not be read: {s.message} This does not mean that nothing was spent. See <Link href="/platform/commercial/costs">What suppliers cost</Link>.
        </span>
      </Notice>
    );
  if (!s.report) return null;
  const r = s.report;
  const cell = (g: CostSum, k: string) => (count(g, k) ? (k === "unknown" ? `${formatInt(count(g, k))} orders` : money("USD", g.classes[k]?.usd_micro)) : <span className="muted">—</span>);
  return (
    <Card
      title="Really spent"
      testId="stored-spend"
      note={
        <>
          From the records of the real orders, {r.start} to {r.end}. An estimate is the amount set aside when ordering; the provider has not confirmed it. Every order:{" "}
          <Link href="/platform/commercial/costs">What suppliers cost</Link>.
        </>
      }
    >
      <DataTable
        testId="stored-spend-table"
        caption="Really spent, by provider"
        empty="No real order is recorded in this period: nothing was spent."
        head={["Provider", "Real orders", "Confirmed by invoice", "Measured", "Estimated", "Not known", "Total"]}
        rows={r.groups
          .filter((g) => g.real_orders)
          .map((g) => ({
            key: g.value ?? "(none)",
            cells: [
              <strong key="n">{g.value ? providerName(g.value) : "Not named"}</strong>,
              formatInt(g.real_orders),
              cell(g, "reconciled"),
              cell(g, "measured"),
              cell(g, "estimated"),
              cell(g, "unknown"),
              amount(g),
            ],
          }))}
      />
    </Card>
  );
}
