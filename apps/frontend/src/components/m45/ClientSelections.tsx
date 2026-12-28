"use client";

/**
 * Mission 45 (UI 11) and 46: what a client would like to have. It is chosen here, taken out as a file, read in again as a draft and decided
 * about by another person. Nothing on this page creates a brand, an account, a budget or a permission, and accepting switches nothing on.
 */
import { useCallback, useId, useState } from "react";
import type { ClientSelection, ClientSelectionView } from "../../contracts/generated";
import { rupeesOfPaisa } from "../../lib/commercial-client";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { clientSelectionApi } from "../../lib/search-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ChooseClient, ConnectedOnly, ReasonDialog, RoleNote, ScopeBar, useAction, useWorkspaceScope } from "../m37/common";
import { SectionGate } from "../m41/common";
import { EmptyState, Notice, PageHeader } from "../ui/primitives";
import { CostsTable, SelectionForm } from "./SelectionForm";

const STATE = { draft: ["Draft", "badge-warn"], accepted: ["Accepted as a plan", "badge-ok"], rejected: ["Rejected", "badge-bad"] } as const;

async function readIn(file: File): Promise<unknown> {
  if (file.size > 100_000) throw new Error("This file is too large. A selection has at most 100 kilobytes."); // the server refuses it too
  return clientSelectionApi.add(await file.text());
}

export function ClientSelectionsView({ mode }: { mode: ApiMode }) {
  return (
    <>
      <PageHeader eyebrow="Workspace" title="Client Studio selections" subtitle="Choose a plan, extras and content, take the choice out as a file, and read a file in as a draft that another person decides about. It stays a plan: nothing is switched on, bought or posted." />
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
      try {
        await fn();
      } finally {
        s.refresh(); // also after a refusal: the costs of today may be other ones now
      }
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
              {d.can_change ? (
                <>
                  <SelectionForm offer={d.offer} />
                  <section className="card">
                    <div className="card-body toolbar" style={{ alignItems: "end" }}>
                      <div className="field">
                        <label htmlFor={`${id}-f`}>Selection file</label>
                        <input id={`${id}-f`} type="file" className="input" accept=".json,application/json" onChange={(e) => setFile(e.target.files?.[0] ?? null)} data-testid="selection-file" />
                      </div>
                      <button type="button" className="btn btn-primary btn-sm" disabled={!file || a.busy} data-testid="selection-import" onClick={() => file && void run(() => readIn(file), "Read. The costs were calculated again. The draft is in the list below.")}>
                        Read as a draft
                      </button>
                    </div>
                  </section>
                </>
              ) : null}
              {d.items.length ? (
                d.items.map((x) => <Selection key={x.selection_id} x={x} busy={a.busy} onAsk={(accept) => setAsked({ x, accept })} />)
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
            void run(() => clientSelectionApi.decide(asked.x.selection_id, asked.accept, note, asked.accept ? (asked.x.costs_now?.total_paisa ?? null) : null), asked.accept ? "Accepted as a plan. Nothing was switched on." : "Rejected.").then(() => setAsked(null))
          }
        >
          <p>{asked.accept ? `You accept the wishes as a plan that costs ${rupeesOfPaisa(asked.x.costs_now?.total_paisa)} before tax with the prices of today. No account, budget or permission follows from it; each is set up and approved on its own page.` : "The draft stays in the list as rejected."}</p>
        </ReasonDialog>
      ) : null}
    </div>
  );
}

function Selection({ x, busy, onAsk }: { x: ClientSelection; busy: boolean; onAsk: (accept: boolean) => void }) {
  const [label, badge] = STATE[x.state];
  const now = x.costs_now;
  const stop = x.review_blocked ?? x.accept_blocked;
  return (
    <section className="card" data-testid="selection" data-state={x.state} aria-labelledby={`sel-${x.selection_id}`}>
      <div className="card-head">
        <h2 id={`sel-${x.selection_id}`}>{x.title}</h2>
        <span className={`badge ${badge}`} data-testid="selection-badge">{label}</span>
      </div>
      <div className="card-body stack">
        <p className="small muted" style={{ margin: 0 }}>
          The file was made on {formatUtc(x.made_at)} and read here on {formatUtc(x.imported_at)}.{x.brands === null ? "" : ` ${x.brands} brand${x.brands === 1 ? "" : "s"}.`}
        </p>
        {x.difference.length ? <div data-testid="selection-difference"><Notice tone="warn">{x.difference.join(" ")}</Notice></div> : null}
        {x.wishes.length ? (
          <div className="table-wrap" tabIndex={0} role="region" aria-label="Wishes">
            <table className="table" data-testid="selection-wishes">
              <thead><tr><th scope="col">Brand</th><th scope="col">Channel</th><th scope="col">Kind of content</th><th scope="col">Pieces a month</th></tr></thead>
              <tbody>{x.wishes.map((w, i) => <tr key={i}><td>{w.brand}</td><td>{w.channel}</td><td>{w.format}</td><td>{w.pieces_per_month}</td></tr>)}</tbody>
            </table>
          </div>
        ) : null}
        {x.costs ? <CostsTable costs={x.costs} /> : null}
        {now && now.total_paisa !== x.costs?.total_paisa ? (
          <div data-testid="selection-now">
            <Notice tone="warn">Since this file was read in, something changed. {now.total_paisa === null ? `Today the costs cannot be calculated. ${now.missing.join(" ")}` : `With the prices of today it costs ${rupeesOfPaisa(now.total_paisa)}.`}</Notice>
          </div>
        ) : null}
        <Notice>This is a wish, not a bill. Nothing was bought, and everything is off.</Notice>
        {x.state === "draft" ? (
          <>
            <span className="btn-row">
              <button type="button" className="btn btn-primary btn-sm" disabled={!!stop || busy || !now || now.total_paisa === null} onClick={() => onAsk(true)} data-testid="selection-accept">Accept as a plan</button>
              <button type="button" className="btn btn-sm" disabled={!!x.review_blocked || busy} onClick={() => onAsk(false)} data-testid="selection-reject">Reject</button>
            </span>
            {stop ? <p className="small muted" style={{ margin: 0 }} data-testid="selection-blocked">{stop}</p> : now?.total_paisa === null ? <p className="small muted" style={{ margin: 0 }} data-testid="selection-blocked">It can be accepted when its costs can be calculated.</p> : null}
          </>
        ) : (
          <p className="small" style={{ margin: 0 }} data-testid="selection-note">{label} on {formatUtc(x.reviewed_at)}: {x.review_note}</p>
        )}
      </div>
    </section>
  );
}
