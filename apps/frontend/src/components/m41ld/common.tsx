"use client";

/**
 * Mission 41 Lane D (operator-approved beyond RC4; sandbox, pre-T00): shared pieces for the category-intelligence
 * pages. Super Admin pages: /platform/taxonomy, /platform/taxonomy/authorizations, /platform/knowledge. Client pages:
 * /workspace/niches, /intelligence/knowledge, /intelligence/why, /learning. Every page talks to the backend only
 * through the BFF; Offline Demo Mode shows that it needs Connected Sandbox Mode instead of sample data.
 */
import Link from "next/link";
import type { ReactNode } from "react";
import { LD_LABEL, ldExplain, levelTitle, type Tone } from "../../lib/category-intel";
import { Icon } from "../ui/Icon";
import { EmptyState, LoadingState, Notice, PageHeader } from "../ui/primitives";
import { SyntheticLabel } from "../SyntheticLabel";

export function LdHeader({ title, subtitle, actions, area }: { title: ReactNode; subtitle: ReactNode; actions?: ReactNode; area: "platform" | "client" }) {
  return (
    <PageHeader
      eyebrow={area === "platform" ? `Platform · ${LD_LABEL}` : LD_LABEL}
      title={title}
      subtitle={subtitle}
      actions={actions}
    />
  );
}

const PLATFORM_TABS = [
  ["/platform/taxonomy", "Taxonomy"],
  ["/platform/taxonomy/authorizations", "Client access"],
  ["/platform/knowledge", "Shared knowledge"],
] as const;
const CLIENT_TABS = [
  ["/workspace/niches", "Brand niches"],
  ["/workspace/strategy", "Content strategy"],
  ["/intelligence/knowledge", "Knowledge levels"],
  ["/intelligence/claims", "Claims"],
  ["/intelligence/withdrawn", "Withdrawn"],
  ["/intelligence/why", "Why this topic"],
  ["/intelligence/agents", "Agents"],
  ["/intelligence/work", "How the work runs"],
  ["/intelligence/brain", "Central Brain"],
  ["/learning", "Learning Center"],
] as const;

export function LdTabs({ area, current }: { area: "platform" | "client"; current: string }) {
  const tabs = area === "platform" ? PLATFORM_TABS : CLIENT_TABS;
  return (
    <nav className="tabs" aria-label={area === "platform" ? "Category intelligence administration" : "Category intelligence"}>
      {tabs.map(([href, label]) => (
        <Link key={href} href={href} className="tab" aria-current={current === href ? "page" : undefined} data-testid={`ld-tab-${label.toLowerCase().replace(/\s+/g, "-")}`}>
          {label}
        </Link>
      ))}
    </nav>
  );
}

/** A refused or failed action: the backend code, its message and a plain-language hint. */
export function LdError({ error, testId = "ld-error" }: { error: unknown; testId?: string }) {
  const e = ldExplain(error);
  return (
    <div className="notice bad" role="alert" data-testid={testId} data-code={e.code}>
      <Icon name="alert" size={16} />
      <div>
        <strong>{e.hint ?? "The system refused the request."}</strong> {e.message} (<code>{e.code}</code>)
        {e.correlationId ? (
          <span className="small muted">
            {" "}· correlation <code>{e.correlationId}</code>
          </span>
        ) : null}
      </div>
    </div>
  );
}

export function LdStatus({ a, testId = "ld-action" }: { a: { done: string | null; error: unknown }; testId?: string }) {
  return (
    <>
      {a.done ? (
        <div role="status" data-testid={`${testId}-done`}>
          <Notice tone="ok">{a.done}</Notice>
        </div>
      ) : null}
      {a.error ? <LdError error={a.error} testId={`${testId}-error`} /> : null}
    </>
  );
}

const BADGE: Record<Tone, string> = { ok: "badge-ok", warn: "badge-warn", bad: "badge-bad", idle: "badge-neutral" };

export function ToneBadge({ tone, children, testId }: { tone: Tone; children: ReactNode; testId?: string }) {
  return (
    <span className={`badge ${BADGE[tone]}`} data-testid={testId}>
      {children}
    </span>
  );
}

const LEVEL_CLASS: Record<string, string> = { shared: "badge-info", client: "badge-accent", brand: "badge-ok" };

export function LevelBadge({ level }: { level: string | null | undefined }) {
  return (
    <span className={`badge ${LEVEL_CLASS[level ?? ""] ?? "badge-neutral"}`} data-testid="ld-level" data-level={level ?? ""}>
      {levelTitle(level)}
    </span>
  );
}

/** Shown only when the backend says the record is synthetic; absent → "not reported", never assumed real. */
export function SyntheticMark({ synthetic }: { synthetic: boolean | null | undefined }) {
  if (synthetic === true) return <SyntheticLabel />;
  if (synthetic === false) return null;
  return <span className="small muted">synthetic: not reported</span>;
}

export function ScopeNote({ children }: { children: ReactNode }) {
  return (
    <p className="small muted" style={{ margin: 0 }}>
      <Icon name="shield" size={13} /> {children}
    </p>
  );
}

export function LabelLine() {
  return (
    <p className="small muted" data-testid="ld-label" style={{ margin: 0 }}>
      Here real collectors, AI services and publishing stay switched off.
    </p>
  );
}

/** No brand to show: still loading the client's brands, or none in scope (never claimed before the client has loaded). */
export function NoBrandInScope({ loading, testId, children }: { loading: boolean; testId: string; children?: ReactNode }) {
  if (loading) return <LoadingState label="Loading the client's brands…" rows={1} />;
  return (
    <EmptyState icon="brand" title="No brand in scope." testId={testId}>
      {children}
    </EmptyState>
  );
}
