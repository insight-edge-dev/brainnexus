"use client";

/** What was given to the reader and is not finished (Mission 45). Shown only when there is something. */
import Link from "next/link";
import type { AssignmentList, WorkAssignment } from "../../contracts/generated";
import { contentHref } from "../../lib/content-client";
import type { ApiMode } from "../../lib/mode";
import { usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { decisionHref, localText, workApi } from "../../lib/work-client";
import { ActionError } from "../m37/common";

const KIND: Record<WorkAssignment["kind"], string> = { approval: "A decision", incident: "An incident", alert: "An alert", hold: "A piece on hold", task: "A task" };

const isLaunch = (a: WorkAssignment) => a.kind === "task" && a.ref.startsWith("launch:");

function hrefOf(a: WorkAssignment, tenant: string | null): string {
  if (isLaunch(a)) return `/onboarding?${tenant ? `tenant=${encodeURIComponent(tenant)}&` : ""}brand=${encodeURIComponent(a.brand_id ?? "")}`;
  if (a.kind === "approval") return decisionHref(a.ref, tenant);
  if (a.kind === "incident") return `/platform/guardian/incidents/${encodeURIComponent(a.ref)}?client=${encodeURIComponent(a.tenant_id)}`;
  if (a.kind === "alert") return "/platform/guardian";
  return a.kind === "hold" ? contentHref(a.ref, tenant) : "/handoffs";
}

export function MineList({ mode, admin }: { mode: ApiMode; admin: boolean }) {
  const list = useSandbox<AssignmentList>(mode, workApi.mine);
  usePoll(list.poll, 60_000, !!list.state.data);
  if (list.state.status === "error" && !list.state.data) return <ActionError error={list.state.error} testId="mine-error" />;
  const items = list.state.data?.items ?? [];
  if (items.length === 0) return null;
  const now = new Date().toISOString();
  return (
    <section className="card" aria-labelledby="mine-h" data-testid="mine">
      <div className="card-head"><h2 id="mine-h">Given to you ({items.length})</h2></div>
      <ul className="list">
        {items.map((a) => {
          const late = a.due_at !== null && new Date(a.due_at).toISOString() < now;
          return (
            <li key={a.assignment_id} className="list-row" data-testid="mine-row" data-kind={a.kind} style={{ flexWrap: "wrap" }}>
              <span className="grow" style={{ minWidth: 200 }}>
                <Link className="list-title" href={hrefOf(a, admin ? a.tenant_id : null)}>{isLaunch(a) ? "The launch of a property" : KIND[a.kind]}</Link>
                <span className="list-sub" style={{ display: "block", whiteSpace: "normal" }}>{[a.note, `from ${a.assigned_by}, ${localText(a.assigned_at)}`].filter(Boolean).join(" · ")}</span>
              </span>
              <span className={`badge ${late ? "badge-bad" : a.accepted_at ? "badge-neutral" : "badge-warn"}`}>{late ? `Late since ${localText(a.due_at)}` : a.due_at ? `Until ${localText(a.due_at)}` : a.accepted_at ? "You have it" : "New"}</span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
