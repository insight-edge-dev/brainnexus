"use client";

/**
 * /platform/decisions (Mission 44; beyond RC4; sandbox, pre-T00): what the owner still has to decide, in plain words, with
 * our recommendation and what follows. GET/POST /sandbox/v1/platform/decisions. A named person records a decision with a
 * note; earlier decisions stay visible. Recording switches nothing on. The paid development test is shown with its money,
 * but it is authorized only by the owner's typed sentence in a terminal.
 */
import Link from "next/link";
import { useCallback, useId, useRef, useState } from "react";
import type { InheritedDecisionItem, InheritedDecisionList, OwnerDecisionGroup, OwnerDecisionIn, OwnerDecisionItem, OwnerDecisionList, OwnerDecisionRecord } from "../../contracts/generated";
import { usdText } from "../../lib/executions-client";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { intentKey } from "../../lib/multiclient-client";
import { decidedNewest, decisionsApi, isOpen, openFirst, OUTCOME_TEXT, readTestMode, type TestMode } from "../../lib/owner-decisions-client";
import { choiceName } from "../../lib/provider-selection-client";
import { usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError, ActionStatus, ConnectedOnly, ReasonDialog, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { EmptyState, Notice, PageHeader } from "../ui/primitives";

const Header = () => (
  <PageHeader eyebrow="Platform" title="Owner decisions" subtitle="What still needs your decision, what we recommend and what follows from it. Record who decided and why." />
);

export function DecisionsView({ mode }: { mode: ApiMode }) {
  return (
    <div className="stack" data-testid="decisions">
      <Header />
      {mode === "offline-demo" ? <ConnectedOnly what="Owner decisions" /> : (
        <>
          <Connected mode={mode} />
          <Inherited mode={mode} />
        </>
      )}
    </div>
  );
}

function Connected({ mode }: { mode: ApiMode }) {
  const list = useSandbox<OwnerDecisionList>(mode, decisionsApi.list);
  const [asking, setAsking] = useState<OwnerDecisionItem | null>(null);
  const act = useAction();
  return (
    <SectionGate state={list.state} retry={list.retry} what="The decisions" testId="decisions-state" rows={4}>
      {(d) => (
        <div className="stack">
          <Notice tone="info">
            A decision recorded here is a record. It does not switch on a provider, spend money, approve content or open production. Those steps keep their own approvals.
          </Notice>
          <strong data-testid="decisions-count">
            {d.open} open · {d.decided} decided
          </strong>
          <ActionStatus a={act} testId="decision" />
          <Questions id="open" title="Open" none="Everything here is decided." items={openFirst(d.items)} groups={d.groups} mode={mode} onDecide={(i) => (act.reset(), setAsking(i))} />
          <Questions id="decided" title="Decided" none="Nothing is decided yet." items={decidedNewest(d.items)} groups={d.groups} mode={mode} folded onDecide={(i) => (act.reset(), setAsking(i))} />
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

const SETS: Record<InheritedDecisionItem["set"], string> = { inherited: "Earlier parts", founder: "Founder", team: "Team" };

/** Every decision taken over from the specification, by its number (V4C30). Its text is private and not part of this software. */
function Inherited({ mode }: { mode: ApiMode }) {
  const r = useSandbox<InheritedDecisionList>(mode, decisionsApi.inherited);
  const act = useAction();
  const [x, setX] = useState<InheritedDecisionItem | null>(null);
  return (
    <SectionGate state={r.state} retry={r.retry} what="The decisions taken over" testId="inherited-state" rows={3}>
      {(d) => (
        <section className="card" aria-labelledby="dec-inherited" data-testid="decisions-inherited">
          <div className="card-head">
            <h2 id="dec-inherited">Taken over from the specification</h2>
            <span className="card-sub" data-testid="inherited-count">{d.total} decisions · {d.open} open · {d.not_named} of them without a named person</span>
          </div>
          <div className="card-body stack">
            <p className="small muted">The text of each decision stands in the private specification under its number.</p>
            <ActionStatus a={act} testId="inherited" />
            <div className="table-wrap" tabIndex={0} role="region" aria-label="Decisions taken over">
              <table className="data-table">
                <thead><tr><th scope="col">Number</th><th scope="col">From</th><th scope="col">Person</th><th scope="col">State</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
                <tbody>
                  {d.items.map((i) => (
                    <tr key={i.item_id} data-testid="inherited" data-item={i.item_id} data-state={i.state}>
                      <th scope="row">{i.item_id}</th>
                      <td data-label="From">{SETS[i.set]}</td>
                      <td data-label="Person">{i.state === "fixed" ? "–" : i.owner_name ? <div>{i.owner_name}<div className="small muted">since {formatUtc(i.named_at)}</div></div> : "not named"}</td>
                      <td data-label="State"><div>{i.state === "fixed" ? "Settled in the specification" : i.state === "decided" ? `Decided ${formatUtc(i.decided_at)}` : "Open"}{i.decision ? <div className="small muted">{i.decision.note}</div> : null}</div></td>
                      <td>{i.recordable ? <button type="button" className="btn btn-sm" data-testid="inherited-open" aria-label={`Name a person or decide ${i.item_id}`} onClick={() => (act.reset(), setX(i))}>{i.owner_name ? "Change…" : "Name or decide…"}</button> : null}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
          {x ? <InheritedForm key={x.item_id} i={x} busy={act.busy} error={act.error} onCancel={() => (act.reset(), setX(null))} onSend={(body, key) => void act.run(async () => {
            const n = await decisionsApi.recordInherited(x.item_id, body, key);
            setX(null);
            r.refresh();
            return `Recorded for ${n.item_id}. Nothing else was changed.`;
          })} /> : null}
        </section>
      )}
    </SectionGate>
  );
}

function InheritedForm({ i, busy, error, onCancel, onSend }: { i: InheritedDecisionItem; busy: boolean; error: unknown; onCancel: () => void; onSend: (body: OwnerDecisionIn, key: string) => void }) {
  const id = useId();
  const [outcome, setOutcome] = useState<OwnerDecisionIn["outcome"]>("later");
  const [name, setName] = useState(i.owner_name ?? "");
  const key = useRef(intentKey("inherited-decision"));
  return (
    <ReasonDialog title={`Decision ${i.item_id}`} confirmLabel="Record it" reasonLabel={outcome === "other" ? "What is decided, and why?" : "Note"} busy={busy} confirmDisabled={name.trim().length < 3} testId="inherited-dialog" onCancel={onCancel} onConfirm={(note) => onSend({ outcome, note, person_name: name.trim(), item_sha256: i.item_sha256, replaces: i.decision?.decision_id ?? null }, key.current)}>
      <p>Read {i.item_id} in the specification first. Recording changes nothing else.</p>
      <fieldset className="fieldset">
        <legend>What do you record?</legend>
        {(["later", "recommendation", "other"] as const).map((o) => (
          <label key={o} className="check-row">
            <input type="radio" name={`${id}-o`} checked={outcome === o} onChange={() => setOutcome(o)} data-testid={`inherited-${o}`} /> {o === "later" ? "Only who answers for it; it stays open" : o === "recommendation" ? "The proposal of the specification applies" : "Something else is decided"}
          </label>
        ))}
      </fieldset>
      <div className="field">
        <label htmlFor={`${id}-n`}>Name of the person who answers for it</label>
        <input id={`${id}-n`} className="input" value={name} maxLength={120} autoComplete="name" onChange={(e) => setName(e.target.value)} data-testid="inherited-name" />
      </div>
      {error ? <ActionError error={error} testId="inherited-dialog-error" /> : null}
    </ReasonDialog>
  );
}

const PAGE = 10;

/** One line for each question; a click shows the recommendation, what follows and the way to decide. Ten at a time. */
function Questions({ id, title, none, items, groups, mode, folded = false, onDecide }: { id: string; title: string; none: string; items: OwnerDecisionItem[]; groups: OwnerDecisionGroup[]; mode: ApiMode; folded?: boolean; onDecide: (i: OwnerDecisionItem) => void }) {
  const [shown, setShown] = useState(folded ? 0 : PAGE);
  const more = Math.min(PAGE, items.length - shown);
  return (
    <section className="card" aria-labelledby={`dec-${id}`} data-testid={`decisions-${id}`}>
      <div className="card-head">
        <h2 id={`dec-${id}`}>{title}</h2>
      </div>
      <div className="card-body stack">
        {items.length ? items.slice(0, shown).map((i, n) => <Item key={i.item_id} i={i} area={groups.find((g) => g.key === i.group)?.title ?? ""} first={!folded && n === 0} mode={mode} onDecide={() => onDecide(i)} />) : <EmptyState icon="check" title={none} />}
        {more > 0 ? (
          <div>
            <button type="button" className="btn btn-sm" onClick={() => setShown(shown + PAGE)} data-testid={`decisions-${id}-more`}>
              Show {more}{shown ? " more" : ""} of {items.length}
            </button>
          </div>
        ) : null}
      </div>
    </section>
  );
}

function Item({ i, area, first, mode, onDecide }: { i: OwnerDecisionItem; area: string; first: boolean; mode: ApiMode; onDecide: () => void }) {
  const [open, setOpen] = useState(first);
  return (
    <details className="decision" open={open} onToggle={(e) => setOpen(e.currentTarget.open)} data-testid="decision-item" data-item={i.item_id} data-open={isOpen(i) ? "true" : "false"}>
      <summary>
        <strong>{i.title}</strong> <span className={`badge ${!i.recordable ? "badge-neutral" : isOpen(i) ? "badge-warn" : "badge-ok"}`}>{!i.recordable ? "in the terminal" : isOpen(i) ? (i.decision ? "later" : "open") : "decided"}</span>
        <span className="small muted" style={{ display: "block" }}>{area}</span>
      </summary>
      {open ? <Facts i={i} mode={mode} onDecide={onDecide} /> : null}
    </details>
  );
}

function Facts({ i, mode, onDecide }: { i: OwnerDecisionItem; mode: ApiMode; onDecide: () => void }) {
  const readable = i.refs.filter((r) => !/^[AO]\d{2}\b/.test(r)); // the numbers of agents and abilities say nothing to a person; the list keeps them
  return (
    <>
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
      {readable.length ? (
        <p className="small muted" data-testid="decision-refs">
          Reference: {readable.join(" · ")}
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
    </>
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
  usePoll(t.poll, 15_000, !!s?.ready);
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
