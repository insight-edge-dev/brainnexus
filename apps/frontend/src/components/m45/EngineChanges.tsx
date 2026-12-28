"use client";

/** Mission 45: a cheaper engine becomes the setting of the brand after a second person approved it, and can be taken back. */
import { useState } from "react";
import type { EngineChange, EngineOption, EngineResults } from "../../contracts/generated";
import { creditsText } from "../../lib/credits";
import { formatUtc } from "../../lib/format";
import { roleBlock } from "../../lib/roles";
import { optionText, providerName } from "../../lib/studio-client";
import { askForEngine, engineBack } from "../../lib/work-registry";
import { ActionStatus, ReasonDialog, useAction } from "../m37/common";
import { ToneBadge } from "../m41ld/common";

const engine = (x: { setting: string }, v: string) => (x.setting === "narration" ? providerName(v) : optionText(v));
const STATE: Record<EngineOption["state"], { tone: "ok" | "warn" | "idle"; text: string }> = {
  ready: { tone: "ok", text: "Can be proposed" },
  not_open: { tone: "idle", text: "Not open to this client" },
  fewer_approved: { tone: "warn", text: "Fewer pieces approved" },
  tried_and_worse: { tone: "warn", text: "Tried here and taken back" },
};
const seconds = (ms: number) => `${(ms / 1000).toFixed(1)} s`;
type Since = NonNullable<EngineChange["since"]>;

/** How people judged the pieces ordered after the change. Going back is proposed here and done with the button below it. */
function SinceChange({ s, enough }: { s: Since; enough: number }) {
  const before = `with the engine before it ${s.approved_before_pct ?? 0} percent of ${s.reviewed_before}`;
  return (
    <p className="small" style={{ margin: 0 }} data-testid="engine-since" data-state={s.state}>
      {s.state === "not_enough_runs" ? (
        <>Not enough runs to judge the change: people decided about {s.reviewed} pieces since then and about {s.reviewed_before} before it, {enough} of each are needed.</>
      ) : (
        <>
          <ToneBadge tone={s.state === "as_good" ? "ok" : "warn"}>{s.state === "as_good" ? "As good as before" : "Going back is proposed"}</ToneBadge> Since the change people approved {s.approved_pct} percent of {s.reviewed} pieces, {before}.
        </>
      )}
    </p>
  );
}
const outcome = (x: EngineChange): string => (x.taken_back ? `Taken back ${formatUtc(x.taken_back.at)} by ${x.taken_back.by}: ${x.taken_back.reason}` : x.applied ? "In force since the approval." : "");

export function EngineChanges({ d, brand, own, roles, onChanged }: { d: EngineResults; brand: string; /** the reader works in this client */ own: boolean; roles: readonly string[] | null; onChanged: () => void }) {
  const a = useAction();
  const [back, setBack] = useState<EngineChange | null>(null);
  const other = own ? null : "Only the client's own team does this.";
  const askBlock = other ?? roleBlock(roles, { what: "Asking for an approval", anyOf: ["publisher", "brand_editor"] });
  const backBlock = other ?? roleBlock(roles, { what: "Taking a change back", anyOf: ["tenant_admin"] });
  const ready = d.options.find((x) => x.state === "ready");
  return (
    <div className="stack" data-testid="engine-changes">
      <h3 style={{ margin: 0 }}>Cheaper and as good</h3>
      <ActionStatus a={a} testId="engine-action" />
      {d.options.length === 0 ? (
        <p className="small muted" style={{ margin: 0 }} data-testid="engine-no-option">
          No cheaper engine is proven for this brand. It takes {d.enough} pieces per engine that people decided about, made by real orders with a confirmed charge.
        </p>
      ) : (
        <ul className="stack" style={{ margin: 0, paddingLeft: "1.1rem" }}>
          {d.options.map((x) => (
            <li key={x.id} data-testid="engine-option">
              <strong>{engine(x, x.from_value)} to {engine(x, x.to_value)}</strong> <ToneBadge tone={STATE[x.state].tone}>{STATE[x.state].text}</ToneBadge>
              <div className="small muted">
                {x.charged_before_microcredits == null || x.charged_after_microcredits == null ? `${x.saving_pct} percent less per ${x.per}.` : `Charged per ${x.per}: ${creditsText(x.charged_before_microcredits)} before, ${creditsText(x.charged_after_microcredits)} after, ${x.saving_pct} percent less.`} Approved: {x.approved_before_pct} percent of {x.reviewed_before} pieces before, {x.approved_after_pct} percent of {x.reviewed_after} after.{x.usual_before_ms != null && x.usual_after_ms != null ? ` Usual time: ${seconds(x.usual_before_ms)} before, ${seconds(x.usual_after_ms)} after.` : ""} {x.setting === "broll" ? "Other topics can also make a difference." : "Other topics or lengths can also make a difference."}
              </div>
            </li>
          ))}
        </ul>
      )}
      {ready ? (
        <div className="stack">
          <p className="small" style={{ margin: 0 }}>Another person has to approve it. Only then this brand uses {engine(ready, ready.to_value)}. Nothing is ordered by it.</p>
          <div>
            <button
              type="button"
              className="btn btn-sm"
              disabled={!!askBlock || a.busy}
              title={askBlock ?? undefined}
              data-testid="engine-ask"
              onClick={() =>
                a.run(async () => {
                  const r = await askForEngine(brand);
                  return r.engine_change ? "Sent. It waits under Approvals for another person." : "The figures changed while you looked. Nothing was proposed.";
                })
              }
            >
              Ask for approval
            </button>
            {askBlock ? <div className="small muted">{askBlock}</div> : null}
          </div>
        </div>
      ) : null}
      {d.changes.length ? (
        <>
          <h3 style={{ margin: 0 }}>Decisions so far</h3>
          <ul className="stack" style={{ margin: 0, paddingLeft: "1.1rem" }}>
            {d.changes.map((x) => (
              <li key={x.execution_id} data-testid="engine-change" data-applied={x.applied}>
                <strong>{engine(x, x.from_value)} to {engine(x, x.to_value)}</strong>, {formatUtc(x.at)}
                <div className="small">{x.applied ? outcome(x) : x.why}</div>
                {x.since ? <SinceChange s={x.since} enough={d.enough} /> : null}
                {x.can_go_back ? (
                  <>
                    <button type="button" className="btn btn-sm" disabled={!!backBlock || a.busy} title={backBlock ?? undefined} onClick={() => setBack(x)} data-testid="engine-back">Go back to {engine(x, x.own_before ?? x.from_value)}</button>
                    {backBlock ? <div className="small muted">{backBlock}</div> : null}
                  </>
                ) : null}
              </li>
            ))}
          </ul>
        </>
      ) : null}
      {back ? (
        <ReasonDialog
          title={`Go back to ${engine(back, back.own_before ?? back.from_value)}`}
          confirmLabel="Go back"
          busy={a.busy}
          reasonLabel="Why (kept with the change)"
          minLength={5}
          testId="engine-dialog"
          onCancel={() => setBack(null)}
          onConfirm={(reason) =>
            a.run(async () => {
              await engineBack({ brand_id: brand, execution_id: back.execution_id, reason });
              onChanged();
              return "The brand uses the engine it had before.";
            }).finally(() => setBack(null))
          }
        >
          <p className="small">The next piece of this brand uses it. Pieces that are already made stay as they are.</p>
        </ReasonDialog>
      ) : null}
    </div>
  );
}
