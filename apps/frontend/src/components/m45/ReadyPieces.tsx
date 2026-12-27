"use client";

/** Mission 45: while nothing is published, the pieces that are ready and what each of them needs next. */
import Link from "next/link";
import { useCallback } from "react";
import { contentApi, statusBadgeClass } from "../../lib/content-client";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { SectionGate } from "../m41/common";

const SHOWN = 5;

export function ReadyPieces({ mode, tenantId, admin }: { mode: ApiMode; tenantId: string | null; admin: boolean }) {
  const load = useCallback(() => contentApi.list({ tenant_id: tenantId, status: ["approved", "scheduled", "publishing"], limit: SHOWN }), [tenantId]);
  const r = useSandbox(mode, load);
  return (
    <section className="card" aria-labelledby="ready-h" data-testid="ready-pieces">
      <div className="card-head">
        <div>
          <h2 id="ready-h">Ready to be published</h2>
          <p>Approved pieces and what each of them needs next.</p>
        </div>
        <Link className="btn btn-sm" href="/content?status=approved&status=scheduled">
          Show all{r.state.data ? ` (${r.state.data.total})` : ""}
        </Link>
      </div>
      <SectionGate state={r.state} retry={r.retry} what="The ready pieces" testId="ready-state" rows={2}>
        {(l) =>
          l.items.length === 0 ? (
            <p className="muted card-pad">
              No piece is approved yet. <Link href="/content?status=awaiting_approval">See what waits for approval</Link>.
            </p>
          ) : (
            <ul className="list">
              {l.items.map((i) => (
                <li key={i.content_id} className="list-row" data-testid="ready-row">
                  <span className="grow" style={{ overflowWrap: "anywhere" }}>
                    <Link className="cell-title" href={`/content/${i.content_id}${admin ? `?tenant=${encodeURIComponent(i.tenant_id)}` : ""}`}>
                      {i.title}
                    </Link>
                    <span className="cell-sub">{i.next_step ?? i.required_action ?? i.reason_text ?? i.status_reason}</span>
                  </span>
                  <span className={`badge ${statusBadgeClass(i.status)}`}>{i.status_label}</span>
                </li>
              ))}
            </ul>
          )
        }
      </SectionGate>
    </section>
  );
}
