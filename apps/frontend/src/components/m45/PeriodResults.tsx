"use client";

/**
 * Mission 45: what was made in the last 1, 7, 30 or 90 days, beside the same number of days before (GET /content/items
 * counts the pieces by their state). Figures of the platforms are not mixed in: they stand under their own heading.
 */
import Link from "next/link";
import { useCallback, useState } from "react";
import type { ContentItemList } from "../../contracts/generated";
import { addDays } from "../../lib/calendar-days";
import { contentApi, type ContentStatus } from "../../lib/content-client";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { useClientRead } from "../ClientReadGate";
import { SectionGate } from "../m41/common";
import { KpiCard } from "../ui/primitives";

export const PERIODS = [1, 7, 30, 90] as const;
export type Period = (typeof PERIODS)[number];

/** The days of this period and of the one before it, both without their last day (UTC; today counts as a whole day). */
export function periodDays(today: string, days: Period): { from: string; to: string; before: string } {
  const to = addDays(today, 1);
  const from = addDays(to, -days);
  return { from, to, before: addDays(from, -days) };
}

const GROUPS: { key: string; label: string; of: readonly ContentStatus[]; icon: "inbox" | "approvals" | "check" | "globe" | "alert"; tone: "" | "amber" | "green" | "cyan" | "red" }[] = [
  { key: "waiting", label: "Waiting for approval", of: ["awaiting_approval"], icon: "approvals", tone: "amber" },
  { key: "approved", label: "Approved or planned", of: ["approved", "scheduled", "publishing"], icon: "check", tone: "green" },
  { key: "published", label: "Published", of: ["published"], icon: "globe", tone: "cyan" },
  { key: "stopped", label: "Sent back or stopped", of: ["revision_required", "failed", "held", "cancelled"], icon: "alert", tone: "red" },
];

/** A state the backend left out makes the whole number unknown, never smaller. */
export function countOf(l: Pick<ContentItemList, "status_counts">, of?: readonly ContentStatus[]): number | null {
  const rows = of ? of.map((s) => l.status_counts.find((c) => c.status === s)?.count) : l.status_counts.map((c) => c.count);
  return rows.some((n) => n === undefined) ? null : rows.reduce<number>((a, n) => a + (n ?? 0), 0);
}

export function changeText(now: number | null, before: number | null, days: Period): string {
  const span = days === 1 ? "the day before" : `the ${days} days before`;
  if (now === null || before === null) return "not reported";
  if (now === before) return `as many as in ${span}`;
  return `${Math.abs(now - before)} ${now > before ? "more" : "fewer"} than in ${span}`;
}

export function PeriodResults({ mode }: { mode: ApiMode }) {
  const [today] = useState(() => new Date().toISOString().slice(0, 10));
  const [days, setDays] = useState<Period>(7);
  const { from, to, before } = periodDays(today, days);
  // a Super Admin who looks at one client gets the figures of this client and brand, not those of everybody
  const read = useClientRead();
  const tenant = read?.tenant_id, brand = read?.brand_id;
  const load = useCallback(() => {
    const whose = { tenant_id: tenant, brand_id: brand, limit: 1 };
    return Promise.all([contentApi.list({ ...whose, created_from: from, created_to: to }), contentApi.list({ ...whose, created_from: before, created_to: from })]);
  }, [from, to, before, tenant, brand]);
  const r = useSandbox(mode, load);
  if (mode !== "connected-sandbox") return null;
  return (
    <section className="card" aria-labelledby="period-h" data-testid="period-results" data-days={days}>
      <div className="card-head">
        <div>
          <h2 id="period-h">What was made</h2>
          <p>Pieces started in this time, by where they stand today.</p>
        </div>
        <div className="tabs" role="group" aria-label="Period">
          {PERIODS.map((d) => (
            <button key={d} type="button" className="tab" aria-pressed={d === days} onClick={() => setDays(d)} data-testid={`period-${d}`}>
              {d === 1 ? "Today" : `${d} days`}
            </button>
          ))}
        </div>
      </div>
      <div className="card-body">
        <SectionGate state={r.state} retry={r.retry} what="The pieces of this period" testId="period-state" rows={1}>
          {([now, then]) => (
            <div className="grid grid-kpi">
              <KpiCard label="Pieces started" value={countOf(now) ?? "not reported"} note={changeText(countOf(now), countOf(then), days)} icon="inbox" testId="period-all" />
              {GROUPS.map((g) => (
                <KpiCard key={g.key} label={g.label} value={countOf(now, g.of) ?? "not reported"} note={changeText(countOf(now, g.of), countOf(then, g.of), days)} icon={g.icon} tone={g.tone} testId={`period-${g.key}`} />
              ))}
            </div>
          )}
        </SectionGate>
        <p className="small muted" style={{ marginBottom: 0 }}>
          Views, likes and other figures come from the platforms once a piece is published: <Link href="/workspace?tab=analytics">figures of the connected channels</Link>.
        </p>
      </div>
    </section>
  );
}
