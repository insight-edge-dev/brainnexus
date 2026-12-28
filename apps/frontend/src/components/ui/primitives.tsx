import { PageBar } from "./PageBar";
import type { ReactNode } from "react";
import { Icon, type IconName } from "./Icon";

export function PageHeader({
  eyebrow,
  title,
  subtitle,
  actions,
}: {
  eyebrow?: string;
  title: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <>
    <div className="page-head">
      <div>
        {eyebrow && <div className="eyebrow">{eyebrow}</div>}
        <h1>{title}</h1>
        {subtitle && <p className="page-sub">{subtitle}</p>}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </div>
    <PageBar />
    </>
  );
}

export function EmptyState({
  icon = "inbox",
  title,
  children,
  testId = "empty-state",
}: {
  icon?: IconName;
  title: string;
  children?: ReactNode;
  testId?: string;
}) {
  return (
    <div className="empty" data-testid={testId}>
      <span className="empty-icon">
        <Icon name={icon} size={20} />
      </span>
      <strong>{title}</strong>
      {children && <p>{children}</p>}
    </div>
  );
}

/** Skeleton loading block. Keeps data-testid="loading-state" for the integration tests. */
export function LoadingState({ label, rows = 3, kpis = 0 }: { label: string; rows?: number; kpis?: number }) {
  return (
    <div className="loading-block" role="status" data-testid="loading-state" aria-live="polite">
      <p className="loading-note">
        <span className="spinner" aria-hidden="true" />
        {label}
      </p>
      {kpis > 0 && (
        <div className="grid grid-kpi" aria-hidden="true">
          {Array.from({ length: kpis }, (_, i) => (
            <div key={i} className="skeleton" style={{ height: 112, borderRadius: 14 }} />
          ))}
        </div>
      )}
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="skeleton" aria-hidden="true" style={{ height: i === 0 ? 180 : 120, borderRadius: 14 }} />
      ))}
    </div>
  );
}

export function KpiCard({
  label,
  value,
  unit,
  note,
  icon,
  tone = "",
  testId,
}: {
  label: string;
  value: ReactNode;
  unit?: string;
  note?: ReactNode;
  icon: IconName;
  tone?: "" | "cyan" | "green" | "amber" | "red";
  testId?: string;
}) {
  return (
    <div className="card kpi is-interactive" data-testid={testId}>
      <div className="kpi-top">
        <span className="kpi-label">{label}</span>
        <span className={`kpi-icon ${tone}`}>
          <Icon name={icon} size={16} />
        </span>
      </div>
      <div className={`kpi-value${typeof value === "string" && /\p{L}{4}/u.test(value) ? " is-word" : ""}`}>
        {value}
        {unit && <> <small>{unit}</small></>}
      </div>
      {note && <div className="kpi-note">{note}</div>}
    </div>
  );
}

export function Notice({ tone = "info", icon, children }: { tone?: "info" | "warn" | "bad" | "ok"; icon?: IconName; children: ReactNode }) {
  const i: IconName = icon ?? (tone === "ok" ? "check" : tone === "info" ? "info" : "alert");
  return (
    <div className={`notice ${tone}`}>
      <Icon name={i} size={16} />
      <div>{children}</div>
    </div>
  );
}

/** Service status value → tone, from real backend strings only. */
export function statusTone(v: string | null | undefined): "ok" | "warn" | "bad" | "idle" {
  if (!v) return "idle";
  const s = v.toLowerCase();
  if (["ok", "healthy", "completed", "go", "accepted", "approval_pending_done"].includes(s)) return "ok";
  if (["unavailable", "failed", "error", "denied", "rejected", "timed_out", "terminated"].includes(s)) return "bad";
  if (["degraded", "pending", "approval_pending", "running", "hold", "held"].includes(s)) return "warn";
  if (["approved", "planned", "prepared", "schedule_prepared"].includes(s)) return "ok";
  if (["proposed", "drafting", "awaiting_approval"].includes(s)) return "warn";
  return "idle";
}

export function StatusBadge({ value, label }: { value: string; label?: string }) {
  const t = statusTone(value);
  const cls = t === "ok" ? "badge-ok" : t === "bad" ? "badge-bad" : t === "warn" ? "badge-warn" : "badge-neutral";
  return <span className={`badge ${cls}`}>{label ?? value.replace(/_/g, " ")}</span>;
}
