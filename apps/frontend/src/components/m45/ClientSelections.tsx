"use client";

/**
 * Mission 45 (UI 11): a selection exported from the Client Studio becomes a draft that another person reviews. Nothing on this page
 * creates a brand, an account, a budget or a permission, and accepting switches nothing on.
 */
import { useCallback, useId, useState } from "react";
import type { ClientSelection, ClientSelectionView } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { clientSelectionApi } from "../../lib/search-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ChooseClient, ConnectedOnly, ReasonDialog, RoleNote, ScopeBar, useAction, useWorkspaceScope } from "../m37/common";
import { SectionGate } from "../m41/common";
import { EmptyState, Notice, PageHeader } from "../ui/primitives";

const STATE = { draft: ["Draft", "badge-warn"], accepted: ["Accepted as a plan", "badge-ok"], rejected: ["Rejected", "badge-bad"] } as const;
const rupees = (n: number) => `INR ${n.toLocaleString("en-IN")}`;

export function ClientSelectionsView({ mode }: { mode: ApiMode }) {
  return (
    <>
      <PageHeader eyebrow="Workspace" title="Client Studio selections" subtitle="Read a selection from the Client Studio as a draft and let another person review it. It stays a plan: nothing is switched on, bought or posted." />
      {mode === "connected-sandbox" ? <Selections mode={mode} /> : <ConnectedOnly what="This page" />}
    </>
  );
}

function Selections({ mode }: { mode: ApiMode }) {
  const scope = useWorkspaceScope(mode);
  const { ready, tenantParam } = scope;
  const load = useCallback(() => (ready ? clientSelectionApi.view(tenantParam) : new Promise<ClientSelectionView>(() => {})), [ready, tenantParam]);
  const s = useSandbox<ClientSelectionView>(mode, load);
  const a = useAction();
  const id = useId();
  const [file, setFile] = useState<File | null>(null);
  const [asked, setAsked] = useState<{ x: ClientSelection; accept: boolean } | null>(null);
  const run = (fn: () => Promise<unknown>, done: string) =>
    a.run(async () => {
      await fn();
      s.refresh();
      return done;
    });
  return (
    <div className="stack" data-testid="studio-selections">
      <ScopeBar scope={scope} />
      <ActionStatus a={a} testId="selection-action" />
      {scope.choose ? <ChooseClient /> : (
        <SectionGate state={s.state} retry={s.retry} what="Selections" testId="selection-state">
          {(d) => (
            <>
              <RoleNote reason={d.why_not} testId="selection-why" />
              {d.can_import ? (
                <section className="card">
                  <div className="card-body toolbar" style={{ alignItems: "end" }}>
                    <div className="field">
                      <label htmlFor={`${id}-f`}>File from the Client Studio</label>
                      <input id={`${id}-f`} type="file" className="input" accept=".json,application/json" onChange={(e) => setFile(e.target.files?.[0] ?? null)} data-testid="selection-file" />
                    </div>
                    <button type="button" className="btn btn-primary btn-sm" disabled={!file || a.busy} data-testid="selection-import" onClick={() => file && void run(async () => clientSelectionApi.add(await file.text()), "Read. The draft is in the list below.")}>
                      Read as a draft
                    </button>
                  </div>
                </section>
              ) : null}
              {d.items.length ? (
                d.items.map((x) => <Selection key={x.receipt_id} x={x} busy={a.busy} onAsk={(accept) => setAsked({ x, accept })} />)
              ) : (
                <EmptyState title="No selection yet" testId="selection-empty">A selection appears here after somebody has read its file.</EmptyState>
              )}
            </>
          )}
        </SectionGate>
      )}
      {asked ? (
        <ReasonDialog
          title={asked.accept ? "Accept as a plan" : "Reject this selection"}
          minLength={5}
          busy={a.busy}
          confirmLabel={asked.accept ? "Accept" : "Reject"}
          onCancel={() => setAsked(null)}
          onConfirm={(note: string) =>
            void run(() => clientSelectionApi.decide(asked.x.receipt_id, asked.accept, note), asked.accept ? "Accepted as a plan. Nothing was switched on." : "Rejected.").then((ok) => {
              if (ok) setAsked(null);
            })
          }
        >
          <p>{asked.accept ? "You accept the wishes as a plan. No account, budget or permission follows from it; each is set up and approved on its own page." : "The draft stays in the list as rejected."}</p>
        </ReasonDialog>
      ) : null}
    </div>
  );
}

function Selection({ x, busy, onAsk }: { x: ClientSelection; busy: boolean; onAsk: (accept: boolean) => void }) {
  const [label, badge] = STATE[x.state];
  const d = x.draft;
  return (
    <section className="card" data-testid="selection" data-state={x.state} aria-labelledby={`sel-${x.receipt_id}`}>
      <div className="card-head">
        <h2 id={`sel-${x.receipt_id}`}>{x.reference}</h2>
        <span className={`badge ${badge}`} data-testid="selection-badge">{label}</span>
      </div>
      <div className="card-body stack">
        <p className="small muted" style={{ margin: 0 }}>
          Made in the Client Studio on {formatUtc(x.issued_at)}, read here on {formatUtc(x.imported_at)}. {d.properties} propert{d.properties === 1 ? "y" : "ies"}, {d.channels} channel{d.channels === 1 ? "" : "s"}.
        </p>
        <Notice>
          The Client Studio estimates {rupees(d.monthly_inr)} a month and {rupees(d.first_month_inr)} for the first one. This is an estimate of a wish, not a bill. The budget here is INR 0, and everything is off.
        </Notice>
        <div className="table-wrap" tabIndex={0} role="region" aria-label="Wishes">
          <table className="table" data-testid="selection-wishes">
            <thead>
              <tr><th scope="col">Property</th><th scope="col">Platform</th><th scope="col">Level</th><th scope="col">Amount</th><th scope="col">Content</th></tr>
            </thead>
            <tbody>
              {d.wishes.map((w, i) => (
                <tr key={i}><td>{w.property}</td><td>{w.platform}</td><td>{w.tier === "premium" ? "Premium" : "Balanced"}</td><td>{w.volume}</td><td>{w.summary}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
        {x.state === "draft" ? (
          <>
            <span className="btn-row">
              <button type="button" className="btn btn-primary btn-sm" disabled={!!x.review_blocked || busy} onClick={() => onAsk(true)} data-testid="selection-accept">Accept as a plan</button>
              <button type="button" className="btn btn-sm" disabled={!!x.review_blocked || busy} onClick={() => onAsk(false)} data-testid="selection-reject">Reject</button>
            </span>
            {x.review_blocked ? <p className="small muted" style={{ margin: 0 }} data-testid="selection-blocked">{x.review_blocked}</p> : null}
          </>
        ) : (
          <p className="small" style={{ margin: 0 }} data-testid="selection-note">{label} on {formatUtc(x.reviewed_at)}: {x.review_note}</p>
        )}
      </div>
    </section>
  );
}
