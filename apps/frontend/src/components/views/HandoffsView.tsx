"use client";

import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import type {
  BrandList,
  CalendarEntryList,
  ContextHandoffCreate,
  ContextHandoffList,
  ContextHandoffOut,
  ContextHandoffResult,
} from "../../contracts/generated";
import { OwnRecordsOnly } from "../ClientReadGate";
import { SyntheticLabel } from "../SyntheticLabel";
import { ConnectionError } from "../ConnectionError";
import { SandboxApiError, sandboxApi } from "../../lib/sandbox-client";
import { useRetryAll, useSandbox } from "../../lib/use-sandbox";
import { formatUtc, humanize, platformLabel, shortId } from "../../lib/format";
import { Icon } from "../ui/Icon";
import { EmptyState, KpiCard, LoadingState, Notice, PageHeader, StatusBadge } from "../ui/primitives";
import { countText } from "../../lib/reported";
import { AssignPerson } from "../m45/AssignPerson";

type Target = ContextHandoffCreate["target_workflow_id"];

/** W20 passport counts exactly as reported; an absent count reads "not reported", never 0. */
export function handoffPassportSummary(r: ContextHandoffResult): string {
  return (
    `${countText(r.sources)} source(s), ${countText(r.hypotheses)} labelled hypothes(i/e)s, ${countText(r.decisions)} decision(s), ` +
    `${countText(r.excluded)} excluded, ${countText(r.conflicts)} conflict ticket(s)`
  );
}
const TARGETS: { value: Target; label: string }[] = [
  { value: "W12", label: "WhatsApp text" },
  { value: "W09", label: "YouTube Short (plan only)" },
  { value: "W10", label: "Image or carousel (plan only)" },
  { value: "W14", label: "Preparing a date (never publishes)" },
];
/** What the receiving part does; its code stands in the title for whoever has to look it up. */
const targetText = (id: string): string => TARGETS.find((t) => t.value === id)?.label ?? "Another part of the system";
const STATUS_LABEL: Record<string, string> = {
  PENDING_ACCEPTANCE: "Pending acceptance",
  ACCEPTED: "Accepted",
  REJECTED: "Rejected",
};
/** A handoff whose due date passed without a decision ran out by itself; it can only be rejected (Mission 45). */
const statusOf = (h: { status: string; expired?: boolean }) => (h.expired ? { value: "rejected", label: "Ran out, not accepted in time" } : { value: STATUS_TONE[h.status] ?? h.status, label: STATUS_LABEL[h.status] ?? h.status });
const STATUS_TONE: Record<string, string> = { PENDING_ACCEPTANCE: "pending", ACCEPTED: "accepted", REJECTED: "rejected" };

function newKey(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `k-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function errText(e: unknown): string {
  if (e instanceof SandboxApiError) return `${e.message} (${e.errorCode})`;
  return e instanceof Error ? e.message : "Unknown error";
}

function isoDay(offset: number): string {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() + offset);
  return d.toISOString().slice(0, 10);
}

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="System"
      title="Context Handoffs"
      subtitle="What one workflow passes on to the next: the approved sources, earlier decisions and rules that belong to a piece. A person accepts each handover."
      actions={
        onRefresh ? (
          <button type="button" className="btn btn-sm" onClick={onRefresh}>
            <Icon name="refresh" size={14} /> Refresh
          </button>
        ) : undefined
      }
    />
  );
}

function HandoffForm({ brandId, onDone }: { brandId: string; onDone: () => void }) {
  const ids = { kind: useId(), subject: useId(), target: useId(), purpose: useId(), due: useId() };
  const loadEntries = useCallback(
    () => (brandId ? sandboxApi.calendarEntries(brandId, isoDay(-14), isoDay(90)) : Promise.resolve<CalendarEntryList>({ counts: {}, items: [] })),
    [brandId],
  );
  const entries = useSandbox<CalendarEntryList>("connected-sandbox", loadEntries);
  const [kind, setKind] = useState<ContextHandoffCreate["subject_kind"]>("calendar_entry");
  const [subject, setSubject] = useState("");
  const [target, setTarget] = useState<Target>("W12");
  const [purpose, setPurpose] = useState("");
  const [due, setDue] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ContextHandoffResult | null>(null);
  const items = entries.state.data?.items ?? [];
  const ready = subject.trim().length > 0 && purpose.trim().length >= 3;

  async function submit() {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const out = await sandboxApi.createContextHandoff(
        { brand_id: brandId, subject_kind: kind, subject_id: subject.trim(), target_workflow_id: target, purpose: purpose.trim(), due_date: due || null },
        newKey(),
      );
      setResult(out);
      if (out.status === "AWAITING_APPROVAL") setPurpose("");
      onDone();
    } catch (err) {
      setError(errText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card" data-testid="handoff-form">
      <div className="card-head">
        <div>
          <h2>Prepare a context handoff</h2>
          <p>The system knows which part receives it. A person is named afterwards, on the handover itself.</p>
        </div>
      </div>
      <div className="card-body stack">
        <div className="grid grid-2">
          <div className="field">
            <label htmlFor={ids.kind}>Subject type</label>
            <select id={ids.kind} className="select" value={kind} disabled={busy} data-testid="handoff-kind"
              onChange={(e) => { setKind(e.target.value as ContextHandoffCreate["subject_kind"]); setSubject(""); }}>
              <option value="calendar_entry">Calendar entry</option>
              <option value="execution">Central Brain run (execution ID)</option>
            </select>
          </div>
          <div className="field">
            <label htmlFor={ids.subject}>{kind === "calendar_entry" ? "Calendar entry" : "Execution ID"}</label>
            {kind === "calendar_entry" ? (
              <select id={ids.subject} className="select" value={subject} disabled={busy} onChange={(e) => setSubject(e.target.value)} data-testid="handoff-subject">
                <option value="">{entries.state.status === "loading" ? "Loading entries…" : items.length ? "Choose an entry" : "No entries in the next 90 days"}</option>
                {items.map((e) => (
                  <option key={e.entry_id} value={e.entry_id}>
                    {e.planned_date} · {platformLabel(e.platform)} · {e.topic} ({humanize(e.status)})
                  </option>
                ))}
              </select>
            ) : (
              <input id={ids.subject} className="input" type="text" maxLength={64} value={subject} disabled={busy} onChange={(e) => setSubject(e.target.value)}
                placeholder="UUID of an earlier run of this brand" data-testid="handoff-subject" />
            )}
          </div>
          <div className="field">
            <label htmlFor={ids.target}>Receiving workflow</label>
            <select id={ids.target} className="select" value={target} disabled={busy} onChange={(e) => setTarget(e.target.value as Target)} data-testid="handoff-target">
              {TARGETS.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
            </select>
          </div>
          <div className="field">
            <label htmlFor={ids.due}>Due date (optional)</label>
            <input id={ids.due} className="input" type="date" value={due} disabled={busy} onChange={(e) => setDue(e.target.value)} />
          </div>
          <div className="field span-2">
            <label htmlFor={ids.purpose}>Purpose</label>
            <input id={ids.purpose} className="input" type="text" maxLength={300} value={purpose} disabled={busy} onChange={(e) => setPurpose(e.target.value)}
              placeholder="Why the next workflow needs this context, in one line" data-testid="handoff-purpose" />
          </div>
        </div>
        <div className="btn-row">
          <button type="button" className="btn btn-primary" onClick={submit} disabled={busy || !brandId || !ready} data-testid="handoff-submit">
            <Icon name="layers" size={14} /> {busy ? "Preparing…" : "Prepare handoff"}
          </button>
        </div>
        {error && <Notice tone="bad">{error}</Notice>}
        {result && (
          <div role="status" data-testid="handoff-result" data-status={result.status}>
            {result.status === "AWAITING_APPROVAL" ? (
              <Notice tone="ok" icon="layers">
                The handover is ready: {handoffPassportSummary(result)}. Nothing was published.{" "}
                <Link href="/approvals">Accept or reject the handoff in Approvals</Link>.
              </Notice>
            ) : (
              <Notice tone="warn">
                {humanize(result.status)}: {result.failure_message ?? result.failure_code ?? "the handoff was not prepared"}. No task record was written.
              </Notice>
            )}
          </div>
        )}
      </div>
    </section>
  );
}

function RefTable({ title, rows, testId }: { title: string; rows: ContextHandoffOut["sources"]; testId: string }) {
  if (rows.length === 0) return null;
  return (
    <div className="stack" data-testid={testId}>
      <h3>{title}</h3>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th scope="col">Item</th>
              <th scope="col">Kind</th>
              <th scope="col">Source</th>
              <th scope="col">Version</th>
              <th scope="col">Link</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((s) => (
              <tr key={s.item_id}>
                <td><code title={s.item_id}>{shortId(s.item_id)}</code></td>
                <td>{humanize(s.kind)}</td>
                <td className="muted">{s.source_ref}</td>
                <td>v{s.version}</td>
                <td>{s.essential ? "essential (subject was built on it)" : `relevance ${s.relevance}`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function HandoffDetail({ taskId }: { taskId: string }) {
  const load = useCallback(() => sandboxApi.contextHandoff(taskId), [taskId]);
  const h = useSandbox<ContextHandoffOut>("connected-sandbox", load);
  if (h.state.status === "error" && h.state.error) return <ConnectionError error={h.state.error} onRetry={h.retry} />;
  if (!h.state.data) return <LoadingState label="Loading the handover…" rows={3} />;
  const d = h.state.data;
  const failed = Object.entries(d.receipt_checks).filter(([, ok]) => !ok);
  return (
    <section className="card" data-testid="handoff-detail">
      <div className="card-head">
        <div>
          <h2>One handover <SyntheticLabel /></h2>
          <p>
            {humanize(d.subject_kind)} <code title={d.subject_id}>{shortId(d.subject_id)}</code> → <span title={`${d.target_workflow_id}, ${d.receiver_role_id}, ${d.receiver_capability_id}`}>{targetText(d.target_workflow_id)}</span> ·
            rules version {d.policy_version} · {d.objective || "no purpose given"}
            {d.due_date ? ` · due ${d.due_date}` : ""}
          </p>
        </div>
        <StatusBadge {...statusOf(d)} />
      </div>
      <div className="card-body stack">
        {d.expired ? <Notice tone="warn">The due date has passed, so this handoff can no longer be accepted. Reject it in Approvals and prepare a new one from the present sources.</Notice> : null}
        <div className="stack" style={{ gap: "0.4rem" }}>
          <h3 style={{ margin: 0 }}>Who takes care of this task</h3>
          <AssignPerson kind="task" refId={d.task_id} tenant={null} />
        </div>
        <Notice tone={failed.length ? "bad" : "ok"} icon="check">
          Receipt {failed.length ? `failed: ${failed.map(([k]) => humanize(k)).join(", ")}` : `checks passed (${Object.keys(d.receipt_checks).length})`}. Seal{" "}
          <code title={d.receipt_sha256}>{shortId(d.receipt_sha256)}</code>: {d.seal_kind}.
        </Notice>
        <RefTable title={`Approved sources (${d.sources.length})`} rows={d.sources} testId="handoff-sources" />
        <RefTable title={`Hypotheses, not binding (${d.hypotheses.length})`} rows={d.hypotheses} testId="handoff-hypotheses" />
        {d.decisions.length > 0 && (
          <div className="stack" data-testid="handoff-decisions">
            <h3>Prior decisions ({d.decisions.length})</h3>
            <ul className="list">
              {d.decisions.map((x) => (
                <li key={x.approval_id} className="list-row">
                  <StatusBadge value={x.decision.toLowerCase()} label={humanize(x.decision)} />
                  <span className="grow">
                    <code title={x.approval_id}>{shortId(x.approval_id)}</code> {x.binding ? "binding: the receiver must respect it" : "informative"}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
        {d.conflicts.length > 0 && (
          <Notice tone="warn" icon="alert">
            {d.conflicts.length} conflict ticket(s): {d.conflicts.map((c) => `${c.title || humanize(c.kind)} (${c.ticket})`).join("; ")}. Both versions stay out of the binding context until a brand
            editor decides.
          </Notice>
        )}
        {d.excluded.length > 0 && (
          <div className="stack" data-testid="handoff-excluded">
            <h3>Excluded ({d.excluded.length})</h3>
            <ul className="list">
              {d.excluded.map((x) => (
                <li key={x.item_id} className="list-row">
                  <code title={x.item_id}>{shortId(x.item_id)}</code> <span className="grow muted">{x.reason}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
        <p className="muted">
          {d.trimmed > 0 ? `${d.trimmed} lower-relevance item(s) trimmed to the context limit of ${d.limit}. ` : `Within the context limit of ${d.limit}. `}
          Task <code title={d.task_id}>{shortId(d.task_id)}</code> · record <code title={d.record_sha256}>{shortId(d.record_sha256)}</code> · scope {d.brand_id}
          {d.property_id ? ` / ${d.property_id}` : ""} · niche {d.niche_id ?? "none"} · recorded {formatUtc(d.created_at)}
          {d.decided_by ? ` · ${humanize(d.status)} by ${d.decided_by}${d.decided_at ? ` at ${formatUtc(d.decided_at)}` : ""}` : ""}.
        </p>
      </div>
    </section>
  );
}

function ConnectedHandoffs() {
  const brands = useSandbox<BrandList>("connected-sandbox", sandboxApi.brands);
  const [brandId, setBrandId] = useState("");
  const [shown, setShown] = useState<string | null>(null);
  const brand = brandId || brands.state.data?.items[0]?.brand_id || "";
  const load = useCallback(
    () => (brand ? sandboxApi.contextHandoffs(brand) : Promise.resolve<ContextHandoffList>({ items: [], next_cursor: null })),
    [brand],
  );
  const list = useSandbox<ContextHandoffList>("connected-sandbox", load);
  const retryAll = useRetryAll(brands.retry, list.retry);
  const failed = [brands, list].find((s) => s.state.status === "error");
  if (failed?.state.error) {
    return (
      <>
        <Header />
        <ConnectionError error={failed.state.error} onRetry={retryAll} />
      </>
    );
  }
  if (!brands.state.data || !list.state.data) {
    return (
      <>
        <Header />
        <LoadingState label="Loading context handoffs…" rows={3} kpis={3} />
      </>
    );
  }
  const items = list.state.data.items;
  const count = (s: string) => items.filter((i) => i.status === s && !i.expired).length;
  const selected = shown ?? items[0]?.task_id ?? null;
  return (
    <>
      <Header onRefresh={list.refresh} />
      <div className="stack">
        {brands.state.data.items.length > 1 && (
          <div className="field">
            <label htmlFor="handoff-brand">Brand</label>
            <select id="handoff-brand" className="select" value={brand} onChange={(e) => { setBrandId(e.target.value); setShown(null); }}>
              {brands.state.data.items.map((b) => <option key={b.brand_id} value={b.brand_id}>{b.name ?? b.brand_id}</option>)}
            </select>
          </div>
        )}
        <div className="grid grid-kpi">
          <KpiCard label="Pending acceptance" value={count("PENDING_ACCEPTANCE")} note="A human accepts each handoff" icon="clock" tone={count("PENDING_ACCEPTANCE") ? "amber" : ""} testId="kpi-handoffs-pending" />
          <KpiCard label="Accepted" value={count("ACCEPTED")} note="Durable task records" icon="check" />
          <KpiCard label="Rejected" value={count("REJECTED")} note="Discarded, never reused" icon="ban" />
        </div>
        <OwnRecordsOnly><HandoffForm brandId={brand} onDone={list.refresh} /></OwnRecordsOnly>
        <section className="card" data-testid="handoff-list">
          <div className="card-head">
            <div>
              <h2>Handoffs</h2>
              <p>One durable task record per handoff. Only the human decision can change after it is written.</p>
            </div>
          </div>
          <div className="card-body">
            {items.length === 0 ? (
              <EmptyState icon="layers" title="No handoffs yet" testId="handoff-empty">
                Prepare one above. A missing, foreign or revoked subject is held before any record is written.
              </EmptyState>
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th scope="col">Status</th>
                      <th scope="col">Subject</th>
                      <th scope="col">To</th>
                      <th scope="col">Context</th>
                      <th scope="col">Recorded</th>
                      <th scope="col"><span className="sr-only">Open</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((i) => (
                      <tr key={i.task_id} data-testid="handoff-row" data-status={i.expired ? "EXPIRED" : i.status}>
                        <td><StatusBadge {...statusOf(i)} /></td>
                        <td>
                          {humanize(i.subject_kind)} <code title={i.subject_id}>{shortId(i.subject_id)}</code>
                        </td>
                        <td>
                          <span title={`${i.target_workflow_id}, ${i.receiver_role_id}, ${i.receiver_capability_id}`}>{targetText(i.target_workflow_id)}</span>
                          {i.due_date ? <div className="cell-sub">due {i.due_date}</div> : null}
                        </td>
                        <td className="muted">
                          {i.sources.length} sources · {i.hypotheses.length} hypotheses · {i.decisions.length} decisions · {i.excluded.length} excluded
                        </td>
                        <td className="nowrap"><time dateTime={i.created_at}>{formatUtc(i.created_at)}</time></td>
                        <td>
                          <button type="button" className="btn btn-sm" onClick={() => setShown(i.task_id)} aria-pressed={selected === i.task_id}>
                            Open
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </section>
        {selected && <HandoffDetail key={selected} taskId={selected} />}
      </div>
    </>
  );
}

export function HandoffsView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo") {
    return (
      <>
        <Header />
        <Notice tone="warn">Context handoffs and their task records are stored by the system. Offline Demo Mode has none to show.</Notice>
      </>
    );
  }
  return <ConnectedHandoffs />;
}
