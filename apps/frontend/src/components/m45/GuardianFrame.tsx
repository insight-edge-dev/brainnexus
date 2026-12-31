"use client";

/** The frame of the watch pages (Mission 45): one title, one row of tabs, one badge for a state. */
import Link from "next/link";
import type { ReactNode } from "react";
import { STATE_BADGE, STATE_TEXT, type State } from "../../lib/guardian-ops-client";
import type { ApiMode } from "../../lib/mode";
import { ConnectedOnly } from "../m37/common";
import { PageHeader } from "../ui/primitives";

export const PLATFORM_TABS = [
  { key: "", label: "Overview" },
  { key: "incidents", label: "Incidents" },
  { key: "soon", label: "What ends soon" },
  { key: "renewals", label: "Renewals" },
  { key: "providers", label: "Providers" },
  { key: "links", label: "Links" },
  { key: "connections", label: "Connections" },
  { key: "endings", label: "Ended rights" },
  { key: "queue", label: "Queue" },
  { key: "capacity", label: "Server" },
  { key: "backups", label: "Backups" },
  { key: "receivers", label: "Alert receivers" },
] as const;
export const CLIENT_TABS = [
  { key: "", label: "Queue" },
  { key: "soon", label: "What ends soon" },
  { key: "renewals", label: "Renewals" },
  { key: "links", label: "Links" },
  { key: "connections", label: "Connections" },
  { key: "endings", label: "Ended rights" },
] as const;
export type Section = (typeof PLATFORM_TABS)[number]["key"];

export function GuardianFrame({ mode, section, title, subtitle, client = false, actions, children }: { mode: ApiMode; section: Section; title: string; subtitle: string; client?: boolean; actions?: ReactNode; children: ReactNode }) {
  const base = client ? "/workspace/watch" : "/platform/guardian";
  return (
    <div className="stack" data-testid="guardian" data-section={section || "overview"}>
      <PageHeader eyebrow={client ? "Client workspace" : "Platform"} title={title} subtitle={subtitle} actions={actions} />
      <nav className="tabs" aria-label="Watch sections" data-testid="guardian-tabs">
        {(client ? CLIENT_TABS : PLATFORM_TABS).map((t) => (
          <Link key={t.key} className="tab" href={t.key ? `${base}/${t.key}` : base} aria-current={t.key === section || (client && !t.key && section === "queue") ? "page" : undefined}>
            {t.label}
          </Link>
        ))}
      </nav>
      {mode === "offline-demo" ? <ConnectedOnly what={title} /> : children}
    </div>
  );
}

export function StateBadge({ state, label }: { state: State; label?: string }) {
  return (
    <span className={`badge ${STATE_BADGE[state]}`} data-testid="state" data-state={state}>
      {label ?? STATE_TEXT[state]}
    </span>
  );
}

export function Card({ title, sub, id, children, actions }: { title: string; sub?: ReactNode; id: string; children: ReactNode; actions?: ReactNode }) {
  return (
    <section className="card" aria-labelledby={`g-${id}`} data-testid={`guardian-${id}`}>
      <div className="card-head">
        <h2 id={`g-${id}`}>{title}</h2>
        {sub ? <span className="card-sub">{sub}</span> : null}
        {actions}
      </div>
      <div className="card-body stack">{children}</div>
    </section>
  );
}
