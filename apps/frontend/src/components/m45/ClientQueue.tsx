"use client";

/**
 * The approvals of one client as the platform team reads them (Mission 46). There is nothing to decide here: the server answers only a
 * read, records it, and refuses every decision that names a client.
 */
import Link from "next/link";
import { useCallback, useState } from "react";
import type { ApprovalItem, ApprovalList } from "../../contracts/generated";
import { contentHref } from "../../lib/content-client";
import { formatUtc, parseSubject } from "../../lib/format";
import { reasonText } from "../../lib/plain-text";
import { sandboxApi } from "../../lib/sandbox-client";
import { useSandbox } from "../../lib/use-sandbox";
import { decisionHref } from "../../lib/work-client";
import { SectionGate } from "../m41/common";
import { EmptyState } from "../ui/primitives";
import { StoppedNote } from "./StoppedNote";

type Tab = "PENDING" | "GO" | "REJECTED" | "REVOKED";
const TABS: [Tab, string, "pending" | "approved" | "rejected" | "revoked"][] = [["PENDING", "Pending", "pending"], ["GO", "Approved", "approved"], ["REJECTED", "Rejected", "rejected"], ["REVOKED", "Revoked", "revoked"]];
const KIND: Record<string, string> = { content: "Content", draft: "Draft", working_step: "Working step" };

function titleOf(i: ApprovalItem): string {
  const title = i.display_title ?? parseSubject(i.title).title;
  return i.group === "working_step" ? reasonText(title) : title;
}

export function ClientQueue({ tenant }: { tenant: string }) {
  const [tab, setTab] = useState<Tab>("PENDING");
  const [workingSteps, setWorkingSteps] = useState(false);
  const [trail, setTrail] = useState<string[]>([]);
  const cursor = trail.at(-1) ?? null;
  const load = useCallback(() => sandboxApi.approvalQueue({ decision: tab, workingSteps, cursor, tenant }), [tab, workingSteps, cursor, tenant]);
  const r = useSandbox<ApprovalList>("connected-sandbox", load);
  const c = r.state.data?.counts ?? null;
  const choose = (k: Tab, steps: boolean) => {
    setTab(k);
    setWorkingSteps(steps);
    setTrail([]);
  };
  return (
    <div data-testid="client-queue" data-tenant={tenant}>
      <div className="toolbar">
        <div className="tabs" role="tablist" aria-label="Approvals of this client">
          {TABS.map(([k, label, count]) => (
            <button key={k} type="button" role="tab" className="tab" aria-selected={tab === k} onClick={() => choose(k, workingSteps)} data-testid={`client-queue-${k}`}>
              {label} {c ? <span className="tab-count">{c[count]}</span> : null}
            </button>
          ))}
        </div>
        <label className="row small" style={{ gap: "0.35rem" }}>
          <input type="checkbox" checked={workingSteps} onChange={(e) => choose(tab, e.target.checked)} /> Show working steps of the Central Brain{c ? ` (${c.working_steps})` : ""}
        </label>
      </div>
      {c?.drafts ? <p className="small muted card-pad" style={{ margin: 0 }} data-testid="client-queue-drafts">{c.drafts === 1 ? "1 of the pending ones is a draft" : `${c.drafts} of the pending ones are drafts`}: a text that is not in the content list.</p> : null}
      <StoppedNote n={c?.stopped} />
      <SectionGate state={r.state} retry={r.retry} what="the approvals of this client" testId="client-queue-state">
        {(q) =>
          q.items.length ? (
            <ul className="list">
              {q.items.map((i) => (
                <li key={i.approval_id} className="list-row" data-testid="client-queue-row" data-decision={i.decision}>
                  <span className="grow">
                    <strong>{titleOf(i)}</strong>
                    <span className="cell-sub">
                      {[KIND[i.group ?? ""], i.about?.format_label, i.about?.status_label, i.brand_name ?? i.brand_id].filter(Boolean).join(" · ")} · asked for on <time dateTime={i.requested_at}>{formatUtc(i.requested_at)}</time>
                    </span>
                  </span>
                  <span className="btn-row">
                    {i.about?.content_id ? <Link className="btn btn-sm" href={contentHref(i.about.content_id, tenant)} aria-label={`Open the piece: ${titleOf(i)}`}>Open the piece</Link> : null}
                    <Link className="btn btn-sm btn-ghost" href={decisionHref(i.approval_id, tenant)} aria-label={`Evidence for ${titleOf(i)}`}>Evidence</Link>
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState icon="inbox" title="No approvals with this status" />
          )
        }
      </SectionGate>
      {trail.length || r.state.data?.next_cursor ? (
        <div className="btn-row card-pad">
          <button type="button" className="btn btn-sm" disabled={!trail.length} onClick={() => setTrail(trail.slice(0, -1))}>Newer</button>
          <button type="button" className="btn btn-sm" disabled={!r.state.data?.next_cursor} onClick={() => r.state.data?.next_cursor && setTrail([...trail, r.state.data.next_cursor])}>Older</button>
        </div>
      ) : null}
    </div>
  );
}
