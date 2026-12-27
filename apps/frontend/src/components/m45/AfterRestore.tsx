"use client";

/** What waits after a backup was put back, until a person compared it (Mission 45, T081). Shown only while something waits. */
import { useId, useState } from "react";
import type { RestoredItem, RestoredList } from "../../contracts/generated";
import { afterRestoreApi } from "../../lib/after-restore-client";
import { formatUtc, humanize, shortId } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { usdOf } from "../../lib/spending-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError, ActionStatus, ReasonDialog, useAction } from "../m37/common";
import { Notice } from "../ui/primitives";

type Part = "posts" | "orders";
const KINDS: Record<Part, RestoredItem["kind"][]> = { posts: ["account", "publication"], orders: ["orders", "paid_run"] };
const WHO: Record<Part, string> = { posts: "A publisher compares this.", orders: "A billing approver of this client compares this." };

function title(x: RestoredItem): string {
  if (x.kind === "orders") return "All orders of this client";
  if (x.kind === "paid_run") return `Paid piece ${shortId(x.ref, 8)}`;
  const account = [x.platform ? humanize(x.platform) : null, x.account_name].filter(Boolean).join(" · ");
  return x.kind === "account" ? `Account ${account}` : `Post for ${account}`;
}

function facts(x: RestoredItem): string {
  if (x.kind === "orders") return `The last order in the backup: ${x.last_known_at ? formatUtc(x.last_known_at) : "none"}. Look at the lists of the providers for later ones.`;
  if (x.kind === "paid_run") return `Started ${x.started_at ? formatUtc(x.started_at) : "at an unknown time"}${x.most_micro_usd ? `, at most ${usdOf(x.most_micro_usd)}` : ""}. Did it go on after the backup?`;
  if (x.kind === "account") return `The last post in the backup: ${x.last_known_at ? formatUtc(x.last_known_at) : "none"}. Look at the channel for later ones.`;
  return `${x.planned_for ? `Planned for ${formatUtc(x.planned_for)}. ` : ""}Not posted when the backup was made. Is it on the channel now?`;
}

export function AfterRestore({ mode, part }: { mode: ApiMode; part: Part }) {
  const r = useSandbox<RestoredList>(mode, afterRestoreApi.get);
  const act = useAction();
  const [ask, setAsk] = useState<{ x: RestoredItem; done: boolean } | null>(null);
  const d = r.state.data;
  if (!d) return null; // without a restore this place is empty; the pages around it say when the connection is lost
  const items = d.waiting.filter((x) => KINDS[part].includes(x.kind));
  if (d.checked && items.length === 0) return <ActionStatus a={act} testId="restored" />;
  const close = () => (act.reset(), setAsk(null));
  return (
    <section className="card" aria-label="After a restore" data-testid="after-restore">
      <div className="card-head">
        <div>
          <h2>A backup was put back</h2>
          <p>{part === "posts" ? "What was posted after the backup is not known here. Nothing goes out until a person compared it with the channels." : "What was ordered after the backup is not known here. Nothing with money is ordered until a person compared it with the providers."}</p>
        </div>
        <span className="badge badge-hold">{items.length} to compare</span>
      </div>
      <div className="card-body stack">
        {!d.checked ? <Notice tone="warn">The restore is not finished. The operator has to finish it; until then nothing goes out at all.</Notice> : null}
        {d.more ? <Notice tone="info">Only the first entries are listed. The others appear when these are decided.</Notice> : null}
        {ask ? null : <ActionStatus a={act} testId="restored" />}
        <ul className="list">
          {items.map((x) => (
            <li key={x.hold_id} className="list-row" data-testid="restored-item" data-kind={x.kind} style={{ flexWrap: "wrap" }}>
              <div className="grow" style={{ minWidth: 220 }}>
                <div className="list-title">{title(x)}{x.brand_name ? ` · ${x.brand_name}` : ""}</div>
                <div className="list-sub" style={{ whiteSpace: "normal" }}>{facts(x)}</div>
              </div>
              {x.you_may_decide ? (
                <div className="row" style={{ gap: "0.35rem", flexWrap: "wrap" }}>
                  {x.kind === "publication" || x.kind === "paid_run" ? <button type="button" className="btn btn-sm" data-testid="restored-done" onClick={() => (act.reset(), setAsk({ x, done: true }))}>Done already…</button> : null}
                  <button type="button" className="btn btn-sm" data-testid="restored-release" onClick={() => (act.reset(), setAsk({ x, done: false }))}>{x.kind === "publication" ? "Not posted…" : "Compared…"}</button>
                </div>
              ) : <span className="small muted" data-testid="restored-who">{WHO[part]}</span>}
            </li>
          ))}
        </ul>
      </div>
      {ask ? <Compare key={`${ask.x.hold_id}-${ask.done}`} {...ask} busy={act.busy} error={act.error} onCancel={close} onSend={(compared, ref) => void act.run(async () => {
        await afterRestoreApi.decide(ask.x.hold_id, { decision: ask.done ? "done" : "release", compared, platform_ref: ref });
        setAsk(null);
        r.refresh();
        return ask.done ? "Recorded. It is never sent or ordered again." : "Recorded. It can go on; the usual checks decide again.";
      })} /> : null}
    </section>
  );
}

function Compare({ x, done, busy, error, onCancel, onSend }: { x: RestoredItem; done: boolean; busy: boolean; error: unknown; onCancel: () => void; onSend: (compared: string, ref: string | null) => void }) {
  const id = useId();
  const [ref, setRef] = useState("");
  const post = x.kind === "publication";
  return (
    <ReasonDialog title={title(x)} confirmLabel={done ? "It is done already" : post ? "It was not posted" : "I compared it"} minLength={10} reasonLabel="Where did you look, and what was there?" busy={busy} confirmDisabled={post && done && !ref.trim()} testId="restored-dialog" onCancel={onCancel} onConfirm={(why) => onSend(why, post && done ? ref.trim() : null)}>
      <p>{facts(x)}</p>
      <p>{done ? "It will never be sent or ordered again." : post ? "It may be posted after this. If it is on the channel already, it would be there twice." : x.kind === "account" ? "New posts may go to this account after this. Posts that were waiting are decided one by one." : "Orders may go out after this. An order that was made after the backup could be paid twice."}</p>
      {post && done ? <div className="field"><label htmlFor={`${id}-r`}>Number of the post on the platform</label><input id={`${id}-r`} className="input" value={ref} maxLength={120} onChange={(e) => setRef(e.target.value)} data-testid="restored-ref" /></div> : null}
      {error ? <ActionError error={error} testId="restored-error" /> : null}
    </ReasonDialog>
  );
}
