"use client";

/**
 * Mission 45 (T23): a real piece stopped because a provider did not answer. What is held, what is kept, and one choice: wait, or
 * go on with another engine that is approved for this client. The choice costs nothing; the new try shows its highest cost first.
 */
import { useMemo } from "react";
import type { ExecutionGraphOut } from "../../contracts/generated";
import { nextVersionApi } from "../../lib/content-client";
import { heldText, keptText, runDecision } from "../../lib/executions-client";
import { formatUtc } from "../../lib/format";
import { spendingApi } from "../../lib/spending-client";
import { ActionStatus, useAction } from "../m37/common";
import { Icon } from "../ui/Icon";
import { RealRun } from "./RealRun";

export function ProviderHold({ g, tenant, author, onDone }: { g: ExecutionGraphOut; tenant: string | null; author: boolean; onDone: () => void }) {
  const a = useAction();
  const h = g.provider_hold;
  // the new try is the next version of the same piece; a run that belongs to no piece starts one of its own
  const next = useMemo(() => (g.content_id ? nextVersionApi(g.content_id, tenant, g.production_run_id ?? g.id) : spendingApi), [g.content_id, g.production_run_id, g.id, tenant]);
  if (!h) return null;
  const choose = (choice: "wait" | "other_engine", engine?: string) =>
    void a.run(async () => {
      await runDecision.provider(tenant, g.id, choice, engine);
      onDone();
      return choice === "wait" ? "Recorded: this piece waits for the provider." : "Recorded: the piece may go on with the other engine.";
    });
  const d = h.decision;
  const other = d?.choice === "other_engine" ? h.others.find((x) => x.engine === d.engine)?.label ?? d.engine : null;
  return (
    <section className="card" aria-label="Held because a provider is unavailable" data-testid="provider-hold" data-provider={h.provider_id}>
      <div className="card-head"><h2><Icon name="clock" /> Held: {h.provider} did not answer</h2></div>
      <div className="card-body stack">
        <p style={{ margin: 0 }} data-testid="hold-parts">{heldText(h)}</p>
        <p className="small" style={{ margin: 0 }} data-testid="hold-meanwhile">
          {keptText(h)} Meanwhile nothing more is ordered for this piece, and the money that was set aside for it is free again. Other pieces go on, as long as they do not need {h.provider}.
        </p>
        <p className="small muted" style={{ margin: 0 }} data-testid="hold-since">
          Stopped {formatUtc(h.since)}. {h.answered_since ? `${h.provider} has answered another order since then (${formatUtc(h.answered_since)}).` : `No later order was answered by ${h.provider} yet. The next try shows whether it works again.`}
        </p>
        {d ? (
          <p style={{ margin: 0 }} data-testid="hold-decision" data-choice={d.choice}>
            {d.choice === "wait" ? `Decision: wait for ${h.provider}` : `Decision: go on with ${other}`} (by {d.by}, {formatUtc(d.at)}).
          </p>
        ) : null}
        {d?.checks.length ? (
          <ul className="as-reasons" data-testid="hold-checks">
            {d.checks.map((c) => (<li key={c.check}>{c.ok ? "Checked" : "Missing"}: {c.detail}</li>))}
          </ul>
        ) : null}
        {h.may_decide ? (
          <span className="btn-row">
            {d?.choice === "wait" ? null : <button type="button" className="btn" disabled={a.busy} onClick={() => choose("wait")} data-testid="hold-wait">Wait for {h.provider}</button>}
            {h.others.filter((x) => x.engine !== d?.engine).map((x) => (
              <button type="button" key={x.engine} className="btn" disabled={a.busy} onClick={() => choose("other_engine", x.engine)} data-testid={`hold-use-${x.engine}`}>Go on with {x.label}</button>
            ))}
          </span>
        ) : (
          <p className="small muted" style={{ margin: 0 }}>An editor, publisher or administrator of the client decides what happens now.</p>
        )}
        {h.may_decide && !h.others.length ? <p className="small muted" style={{ margin: 0 }} data-testid="hold-no-other">No other engine can make this part, so the piece can only wait.</p> : null}
        <ActionStatus a={a} testId="hold" />
        {h.piece && author ? (
          <RealRun
            api={next}
            heading={d?.choice === "wait" ? "Try it again" : `Make it with ${other}`}
            contentId={g.content_id}
            intro="A new try is the next version of this piece, with its own highest cost. What is already made is used again. Looking costs nothing."
            piece={async () => ({ piece: h.piece!, people: null })}
            signature={JSON.stringify(h.piece)}
            disabled={a.busy}
            tenant={tenant}
          />
        ) : null}
      </div>
    </section>
  );
}
