"use client";

/**
 * /factory (Mission 45): how many pieces of a brand are made at the same time. The figures are counted from the stored runs;
 * nobody types them. A review proposes a number, a second person approves it, and the queue follows from the next start on.
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { AgentFactoryList, AgentFactoryResult, BrandList, BrandPlaces, MeasuredReviewIn } from "../../contracts/generated";
import { humanize } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { sandboxApi } from "../../lib/sandbox-client";
import { usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { decisionHref, localText, workApi } from "../../lib/work-client";
import { ActionError, ActionStatus, ReasonDialog, useAction } from "../m37/common";
import { Kv, SectionGate } from "../m41/common";
import { useShellStatus } from "../shell/ShellStatus";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { EmptyState, Notice, PageHeader } from "../ui/primitives";

const NO_BRANDS: BrandList["items"] = [];
const HOURS = [6, 24, 72] as const;
const FOUND: Record<string, string> = {
  scale_up: "More at the same time would clear the queue",
  scale_down: "Fewer at the same time are enough",
  hold_current: "The present number fits",
  queue_and_monitor: "A short rush; it clears by itself",
  backpressure: "A limit stops more at the same time",
  hold_no_evidence: "Not enough measured work to say anything",
  replace_failed_workers: "Too many pieces fail; more at the same time would not help",
  fix_dependency: "Something before or after the work is slow, not the number of places",
};

function stateOf(r: AgentFactoryResult): [string, string] {
  if (r.activated) return ["badge-ok", "In force"];
  if (!r.approval_id) return ["badge-neutral", "No change proposed"];
  if (!r.approval_decision || r.approval_decision === "PENDING") return ["badge-warn", "Waits for a decision"];
  return r.approval_decision === "GO" ? ["badge-neutral", r.measured_here ? "Approved, not in force now" : "Approved as a proposal only"] : ["badge-neutral", "Not approved"];
}

export function BrandPlacesView({ mode }: { mode: ApiMode }) {
  const brands = useSandbox<BrandList>(mode, sandboxApi.brands);
  const items = brands.state.data?.items ?? NO_BRANDS;
  const [chosen, setChosen] = useState("");
  const id = useId();
  const me = useShellStatus().portal.data;
  const brand = items.some((b) => b.brand_id === chosen) ? chosen : (items[0]?.brand_id ?? "");
  return (
    <div className="stack" data-testid="places">
      <PageHeader
        eyebrow="Quality and learning"
        title="Pieces at the same time"
        subtitle="Counted from the stored work of a brand. A second person approves a change; then the queue follows it."
        actions={
          items.length > 1 ? (
            <span className="field"><label htmlFor={id}>Brand</label>
              <select id={id} className="select" value={brand} onChange={(e) => setChosen(e.target.value)} data-testid="places-brand">{items.map((b) => <option key={b.brand_id} value={b.brand_id}>{b.name ?? b.brand_id}</option>)}</select>
            </span>
          ) : undefined
        }
      />
      <SectionGate state={brands.state} retry={brands.retry} what="The brands" testId="places-brands">
        {() => (brand ? <OfBrand key={brand} mode={mode} brand={brand} /> : me?.platform_role === "platform_admin" ? (
          <EmptyState title="Each client sets this for its own brands" testId="places-no-brand">
            The people of a client see and change it here after they sign in. Your view of all clients is the <Link href="/operations">Operations Center</Link>.
          </EmptyState>
        ) : <EmptyState title="No brand yet" testId="places-no-brand" />)}
      </SectionGate>
    </div>
  );
}

function OfBrand({ mode, brand }: { mode: ApiMode; brand: string }) {
  const me = useShellStatus().portal.data;
  const roles = me?.roles ?? [];
  const [hours, setHours] = useState<(typeof HOURS)[number]>(24);
  const load = useCallback(() => workApi.places(brand, hours), [brand, hours]);
  const now = useSandbox<BrandPlaces>(mode, load);
  const loadList = useCallback(() => sandboxApi.factoryProposals(brand), [brand]);
  const list = useSandbox<AgentFactoryList>(mode, loadList);
  usePoll(now.poll, 30_000, !!now.state.data);
  const a = useAction();
  const [ask, setAsk] = useState<"review" | "end" | null>(null);
  const mayAsk = roles.some((r) => r === "publisher" || r === "brand_editor");
  const mayEnd = roles.includes("tenant_admin") || me?.platform_role === "platform_admin";
  const after = (msg: string) => (setAsk(null), now.refresh(), list.refresh(), msg);
  return (
    <>
      <ActionStatus a={a} testId="places" />
      <section className="card" aria-labelledby="places-now">
        <div className="card-head">
          <h2 id="places-now">Now</h2>
          <span className="btn-row">
            {mayAsk ? <button type="button" className="btn btn-sm btn-primary" disabled={a.busy} onClick={() => (a.reset(), setAsk("review"))} data-testid="places-review">Check the number…</button> : <span className="reason">A person with the role publisher or brand editor asks for a check.</span>}
            {now.state.data?.current && mayEnd ? <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => (a.reset(), setAsk("end"))} data-testid="places-end">Back to the limit of the client…</button> : null}
          </span>
        </div>
        <SectionGate state={now.state} retry={now.retry} what="The present number" testId="places-state">
          {(d) => (
            <div className="card-body stack">
              {now.lost ? <Notice tone="warn">No connection. These figures are old.</Notice> : null}
              <dl className="kv">
                <Kv label="At most at the same time" value={<strong data-testid="places-in-force">{d.in_force}</strong>} />
                <Kv label="Because" value={d.current ? `approved by ${d.current.decided_by} on ${localText(d.current.since)} (before: ${d.current.places_before})` : "this is the limit of the client; the brand has no number of its own"} />
                <Kv label="Limit of the client" value={String(d.client_limit)} />
                <Kv label="Running now / waiting" value={`${d.running} / ${d.waiting}`} />
                <Kv label="One place makes in an hour" value={d.per_place_hour === null ? "not known: nothing was finished in this time" : `${d.per_place_hour} ${d.per_place_hour === 1 ? "piece" : "pieces"}`} />
              </dl>
              <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap" }}>
                <h3 style={{ margin: 0 }}>Measured work</h3>
                <span className="btn-row" role="group" aria-label="Period">{HOURS.map((h) => <button key={h} type="button" className="btn btn-sm" aria-pressed={hours === h} onClick={() => setHours(h)}>{h === 72 ? "3 days" : `${h} hours`}</button>)}</span>
              </div>
              {d.windows.every((w) => w.arrivals + w.completed + w.failed + w.backlog_end === 0) ? (
                <EmptyState title="No automated work in this time" testId="places-none" />
              ) : (
                <div className="table-wrap" tabIndex={0} role="region" aria-label="Measured work">
                  <table data-testid="places-windows">
                    <thead><tr><th scope="col">From</th><th scope="col" className="num">New</th><th scope="col" className="num">Made</th><th scope="col" className="num">Failed</th><th scope="col" className="num">Waiting at the end</th><th scope="col" className="num">Began late</th></tr></thead>
                    <tbody>{d.windows.map((w) => <tr key={w.window_start}><th scope="row" className="nowrap">{localText(w.window_start)}</th><td className="num">{w.arrivals}</td><td className="num">{w.completed}</td><td className="num">{w.failed}</td><td className="num">{w.backlog_end}</td><td className="num">{w.sla_misses}</td></tr>)}</tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </SectionGate>
      </section>
      <section className="card" aria-labelledby="places-checks">
        <div className="card-head"><h2 id="places-checks">Checks and decisions</h2></div>
        <SectionGate state={list.state} retry={list.retry} what="The checks" testId="places-list-state">
          {(d) =>
            d.items.length === 0 ? <EmptyState title="Nothing was checked yet" testId="places-empty" /> : (
              <ul className="list">
                {d.items.map((r) => (
                  <li key={r.execution_id} className="list-row" data-testid="places-check" data-active={r.activated} style={{ flexWrap: "wrap" }}>
                    <span className={`badge ${stateOf(r)[0]}`}>{stateOf(r)[1]}</span>
                    <span className="grow" style={{ minWidth: 220 }}>
                      <span className="list-title" style={{ whiteSpace: "normal" }}>{r.action ? (FOUND[r.action] ?? humanize(r.action)) : (r.failure_message ?? "The check did not finish")}{r.approval_id && r.current_workers != null ? `: ${r.current_workers} to ${r.recommended_workers}` : ""}</span>
                      <span className="list-sub" style={{ display: "block", whiteSpace: "normal" }}>{localText(r.created_at ?? null)}{r.measured_here ? "" : " · with figures a person stated; it changes nothing by itself"}{r.holds?.length ? ` · ${r.holds.join("; ")}` : ""}</span>
                    </span>
                    {r.approval_id ? <Link className="btn btn-sm" href={decisionHref(r.approval_id, null)}>{!r.approval_decision || r.approval_decision === "PENDING" ? "Decide" : "Decision"}</Link> : null}
                  </li>
                ))}
              </ul>
            )
          }
        </SectionGate>
      </section>
      {ask === "review" ? <ReviewDialog brand={brand} hours={hours} busy={a.busy} error={a.error} onCancel={() => setAsk(null)} onSend={(b) => void a.run(async () => { const r = await workApi.checkPlaces(b); return after(r.approval_id ? `Proposed: ${r.current_workers} to ${r.recommended_workers}. A second person decides.` : `${FOUND[r.action ?? ""] ?? "No change is proposed"}. Nothing changes.`); })} /> : null}
      {ask === "end" ? (
        <ReasonDialog title="Back to the limit of the client?" confirmLabel="Change it" minLength={5} busy={a.busy} testId="places-end-dialog" onCancel={() => setAsk(null)} onConfirm={(reason) => void a.run(async () => (await workApi.endPlaces({ brand_id: brand, reason }), after("Changed. The limit of the client counts from the next start on.")))}>
          <p>The approved number ends. What runs now goes on.</p>
          {a.error ? <ActionError error={a.error} /> : null}
        </ReasonDialog>
      ) : null}
    </>
  );
}

function ReviewDialog({ brand, hours, busy, error, onSend, onCancel }: { brand: string; hours: MeasuredReviewIn["hours"]; busy: boolean; error: unknown; onSend: (b: MeasuredReviewIn) => void; onCancel: () => void }) {
  const ids = { wait: useId(), quota: useId() };
  const [wait, setWait] = useState("60");
  const [quota, setQuota] = useState("");
  const n = (s: string, max: number) => (/^\d+$/.test(s.trim()) && Number(s) >= 1 && Number(s) <= max ? Number(s) : null);
  const w = n(wait, 1440);
  const q = quota.trim() === "" ? null : n(quota, 100_000);
  const ok = w !== null && (quota.trim() === "" || q !== null);
  return (
    <ConfirmDialog title="Check the number" confirmLabel="Check it" busy={busy} confirmDisabled={!ok} testId="places-review-dialog" onCancel={onCancel} onConfirm={() => ok && w !== null && onSend({ brand_id: brand, hours, longest_wait_minutes: w, provider_pieces_per_hour: q })}>
      <p>The work of the last {hours === 72 ? "3 days" : `${hours} hours`} is counted. Nothing changes before a second person approves it.</p>
      <div className="field"><label htmlFor={ids.wait}>A piece may wait at most (minutes)</label><input id={ids.wait} className="input" inputMode="numeric" value={wait} onChange={(e) => setWait(e.target.value)} data-testid="places-wait" /></div>
      <div className="field"><label htmlFor={ids.quota}>Pieces per hour the accounts at the providers allow (optional)</label><input id={ids.quota} className="input" inputMode="numeric" value={quota} onChange={(e) => setQuota(e.target.value)} /><span className="small muted">Without it the number is never raised, only lowered.</span></div>
      {error ? <ActionError error={error} /> : null}
    </ConfirmDialog>
  );
}
