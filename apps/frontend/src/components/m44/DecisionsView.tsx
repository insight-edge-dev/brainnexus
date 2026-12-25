"use client";

/**
 * /platform/decisions (Mission 44; beyond RC4; sandbox, pre-T00): what the owner still has to decide, in plain words, with
 * our recommendation and what follows. GET/POST /sandbox/v1/platform/decisions. A named person records a decision with a
 * note; earlier decisions stay visible. Recording switches nothing on. The paid development test is shown with its money,
 * but it is authorized only by the owner's typed sentence in a terminal.
 */
import Link from "next/link";
import { useCallback, useId, useRef, useState } from "react";
import type { OwnerDecisionIn, OwnerDecisionItem, OwnerDecisionList, OwnerDecisionRecord } from "../../contracts/generated";
import { usdText } from "../../lib/executions-client";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { intentKey } from "../../lib/multiclient-client";
import { decisionsApi, isOpen, OUTCOME_TEXT, readTestMode, type TestMode } from "../../lib/owner-decisions-client";
import { choiceName } from "../../lib/provider-selection-client";
import { usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError, ActionStatus, ConnectedOnly, ReasonDialog, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { EmptyState, Notice, PageHeader } from "../ui/primitives";

const Header = () => (
  <PageHeader eyebrow="Platform · Super Admin" title="Owner decisions" subtitle="What still needs your decision, what we recommend and what follows from it. Record who decided and why." />
);

export function DecisionsView({ mode }: { mode: ApiMode }) {
  return (
    <div className="stack" data-testid="decisions">
      <Header />
      {mode === "offline-demo" ? <ConnectedOnly what="Owner decisions" /> : <Connected mode={mode} />}
    </div>
  );
}

function Connected({ mode }: { mode: ApiMode }) {
  const list = useSandbox<OwnerDecisionList>(mode, decisionsApi.list);
  const [all, setAll] = useState(false);
  const [asking, setAsking] = useState<OwnerDecisionItem | null>(null);
  const act = useAction();
  return (
    <SectionGate state={list.state} retry={list.retry} what="The decisions" testId="decisions-state" rows={4}>
      {(d) => (
        <div className="stack">
          <Notice tone="info">
            A decision recorded here is a record. It does not switch on a provider, spend money, approve content or open production. Those steps keep their own approvals.
          </Notice>
          <div className="row" style={{ flexWrap: "wrap", gap: "0.8rem" }}>
            <strong data-testid="decisions-count">
              {d.open} open · {d.decided} decided
            </strong>
            <label className="row small" style={{ gap: "0.35rem" }}>
              <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} data-testid="decisions-all" /> Show decided ones too
            </label>
          </div>
          <ActionStatus a={act} testId="decision" />
          {d.groups.map((g) => {
            const items = d.items.filter((i) => i.group === g.key && (all || isOpen(i) || !i.recordable));
            return (
              <section key={g.key} className="card" aria-labelledby={`dec-${g.key}`} data-testid={`decisions-${g.key}`}>
                <div className="card-head">
                  <h2 id={`dec-${g.key}`}>{g.title}</h2>
                  {g.key === "placements" ? <span className="card-sub">{d.items.filter((i) => i.group === g.key).reduce((n, i) => n + i.refs.length, 0)} places where the plan names a skill that no workflow can reach yet, as {d.items.filter((i) => i.group === g.key).length} questions.</span> : null}
                </div>
                <div className="card-body stack">
                  {items.length ? items.map((i) => <Item key={i.item_id} i={i} mode={mode} onDecide={() => (act.reset(), setAsking(i))} />) : <EmptyState icon="check" title="Everything here is decided." />}
                </div>
              </section>
            );
          })}
          {asking ? (
            <Decide
              key={asking.item_id}
              i={asking}
              busy={act.busy}
              error={act.error}
              onCancel={() => (act.reset(), setAsking(null))}
              onSend={(body, key) =>
                void act.run(async () => {
                  const r = await decisionsApi.record(asking.item_id, body, key);
                  setAsking(null);
                  list.refresh();
                  return `Recorded: ${r.title}. Nothing else was changed.`;
                })
              }
            />
          ) : null}
        </div>
      )}
    </SectionGate>
  );
}

function Item({ i, mode, onDecide }: { i: OwnerDecisionItem; mode: ApiMode; onDecide: () => void }) {
  return (
    <article className="decision" data-testid="decision-item" data-item={i.item_id} data-open={isOpen(i) ? "true" : "false"} aria-labelledby={`t-${i.item_id}`}>
      <div className="row" style={{ justifyContent: "space-between", gap: "0.6rem", flexWrap: "wrap" }}>
        <h3 id={`t-${i.item_id}`}>{i.title}</h3>
        <span className={`badge ${!i.recordable ? "badge-neutral" : isOpen(i) ? "badge-warn" : "badge-ok"}`}>{!i.recordable ? "in the terminal" : isOpen(i) ? "open" : "decided"}</span>
      </div>
      <p>{i.question}</p>
      <dl className="decision-facts">
        <div>
          <dt>We recommend</dt>
          <dd>{i.recommendation}</dd>
        </div>
        <div>
          <dt>What follows</dt>
          <dd>{i.effect}</dd>
        </div>
        <div>
          <dt>Where</dt>
          <dd>{i.link ? <Link href={i.link}>{i.where}</Link> : i.where}</dd>
        </div>
      </dl>
      {i.refs.length ? (
        <p className="small muted" data-testid="decision-refs">
          Reference: {i.refs.join(" · ")}
        </p>
      ) : null}
      {i.recordable ? null : <TestModePanel mode={mode} />}
      {i.decision ? <Recorded r={i.decision} now /> : null}
      {i.earlier.length ? (
        <details className="small">
          <summary>Earlier decisions ({i.earlier.length})</summary>
          {i.earlier.map((r) => (
            <Recorded key={r.decision_id} r={r} />
          ))}
        </details>
      ) : null}
      {i.recordable ? (
        <div>
          <button type="button" className="btn btn-sm" onClick={onDecide} data-testid="decision-open">
            {i.decision ? "Change the decision…" : "Record a decision…"}
          </button>
        </div>
      ) : null}
    </article>
  );
}

function Recorded({ r, now = false }: { r: OwnerDecisionRecord; now?: boolean }) {
  return (
    <div className="decision-record" data-testid={now ? "decision-current" : "decision-earlier"}>
      <strong>{OUTCOME_TEXT[r.outcome]}</strong>: {r.note}
      <div className="small muted">
        {r.person_name} · {formatUtc(r.decided_at)} · entered by {r.decided_by}
      </div>
      {now && !r.same_wording ? <div className="small">The text of this question changed after the decision. Please check it again.</div> : null}
    </div>
  );
}

function Decide({ i, busy, error, onCancel, onSend }: { i: OwnerDecisionItem; busy: boolean; error: unknown; onCancel: () => void; onSend: (body: OwnerDecisionIn, key: string) => void }) {
  const id = useId();
  const [outcome, setOutcome] = useState<OwnerDecisionIn["outcome"]>("recommendation");
  const [name, setName] = useState("");
  const key = useRef(intentKey("owner-decision")); // one key for this dialog: a second click records nothing twice
  return (
    <ReasonDialog
      title={i.title}
      confirmLabel="Record the decision"
      reasonLabel={outcome === "other" ? "What do you decide, and why?" : "Note"}
      busy={busy}
      confirmDisabled={name.trim().length < 3}
      testId="decision-dialog"
      onCancel={onCancel}
      onConfirm={(note) => onSend({ outcome, note, person_name: name.trim(), item_sha256: i.item_sha256, replaces: i.decision?.decision_id ?? null }, key.current)}
    >
      <p>{i.question}</p>
      <p className="small muted">We recommend: {i.recommendation}</p>
      <fieldset className="fieldset">
        <legend>Your decision</legend>
        {(["recommendation", "other", "later"] as const).map((o) => (
          <label key={o} className="check-row">
            <input type="radio" name={`${id}-o`} checked={outcome === o} onChange={() => setOutcome(o)} data-testid={`decision-${o}`} /> {o === "recommendation" ? "Follow the recommendation" : o === "other" ? "Decide something else" : "Decide later"}
          </label>
        ))}
      </fieldset>
      <div className="field">
        <label htmlFor={`${id}-n`}>Name of the person who decides</label>
        <input id={`${id}-n`} className="input" value={name} maxLength={120} autoComplete="name" onChange={(e) => setName(e.target.value)} data-testid="decision-name" />
      </div>
      {error ? <ActionError error={error} testId="decision-dialog-error" /> : null}
    </ReasonDialog>
  );
}

/** Read only. The money is counted over all test approvals of this installation. */
function TestModePanel({ mode }: { mode: ApiMode }) {
  const load = useCallback(() => readTestMode(), []);
  const t = useSandbox<{ status: TestMode | null }>(mode, load);
  const s = t.state.data?.status ?? null;
  usePoll(t.refresh, 15_000, !!s?.ready);
  if (t.state.error) return <ActionError error={t.state.error} testId="test-mode-error" />;
  if (!t.state.data) return <p className="small muted">Reading the state of the test…</p>;
  if (!s)
    return (
      <p className="small" data-testid="test-mode" data-state="absent">
        The development test is not part of this version yet, so spending is <strong>not reported</strong>. No paid order can be sent.
      </p>
    );
  const cells = (x: { limit: number; spent: number; reserved: number; left: number }) => [x.limit, x.spent, x.reserved, x.left].map((v, k) => <td key={k}>{usdText(v)}</td>);
  return (
    <div className="stack" data-testid="test-mode" data-state={s.stopped ? "stopped" : s.ready ? "ready" : "closed"}>
      <p className="small">
        <strong>{s.stopped ? "Stopped" : s.ready ? "Authorized and ready" : s.mode === "staging" ? "Another approval path is in use" : "Not authorized"}</strong>
        {s.stopped ? `: ${s.stopped.reason} (${formatUtc(s.stopped.stopped_at)})` : s.closed_because ? `: ${s.closed_because}` : ""}
      </p>
      <div className="table-wrap">
        <table>
          <caption>Money of the development test</caption>
          <thead>
            <tr>
              {["Provider", "Limit", "Spent", "Reserved", "Left", "What is missing"].map((h) => (
                <th key={h} scope="col">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {s.providers.map((p) => (
              <tr key={p.provider_id} data-testid="test-mode-provider">
                <th scope="row">{choiceName(p.provider_id)}</th>
                {cells({ limit: p.limit_microcredits, spent: p.spent_microcredits, reserved: p.reserved_microcredits, left: p.remaining_microcredits })}
                <td className="small">{p.ready ? "ready" : p.reasons.map((r) => r.message).join(" ") || "not reported"}</td>
              </tr>
            ))}
            <tr>
              <th scope="row">Together</th>
              {cells({ limit: s.total_limit_microcredits, spent: s.total_spent_microcredits, reserved: s.total_reserved_microcredits, left: s.total_remaining_microcredits })}
              <td />
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  );
}
