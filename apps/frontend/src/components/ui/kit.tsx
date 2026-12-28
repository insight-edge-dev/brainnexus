"use client";

/**
 * Shared pieces for every page (Mission 45): the row of filters, the table that becomes cards on a phone, the drawer with
 * details beside the page and the one tag for a state. With PageHeader, EmptyState, LoadingState, Notice (primitives),
 * SectionGate (m41/common), Pager and ReasonDialog (m37/common) and surface.tsx a page needs no design of its own.
 */
import { useRef, type ReactNode } from "react";
import { Icon } from "./Icon";
import { useModal } from "../../lib/use-modal";

/** The states a record can be in, told apart everywhere with the same word and tone. */
const STATES = {
  sample: ["Sample", "info"], requested: ["Requested", "warn"], waiting: ["Waiting for a person", "warn"], approved: ["Approved", "ok"], staged: ["Prepared, not carried out", "info"],
  running: ["Running", "info"], observed: ["Confirmed", "ok"], done: ["Done", "ok"], old: ["Out of date", "warn"], unknown: ["Not known", ""], unavailable: ["Not available", ""],
  blocked: ["Blocked", "bad"], paused: ["Paused", "warn"], off: ["Off", ""], error: ["Failed", "bad"], archived: ["Archived", ""],
} as const;
export type StateName = keyof typeof STATES;

export function StateTag({ state, children, testId }: { state: StateName; children?: ReactNode; testId?: string }) {
  const [word, tone] = STATES[state];
  return (
    <span className={`pill ${tone}`} data-state={state} data-testid={testId}>
      {tone ? <span className={`dot ${tone === "info" ? "live" : tone}`} aria-hidden="true" /> : null}
      {children ?? word}
    </span>
  );
}

/** Search and filters above a list, in one row that wraps. `count` says what the filters leave. */
export function FilterRow({ search, onSearch, searchLabel = "Search", children, count, onReset, testId = "filters" }: { search?: string; onSearch?: (v: string) => void; searchLabel?: string; children?: ReactNode; count?: string; onReset?: () => void; testId?: string }) {
  return (
    <div className="toolbar" role="search" aria-label="Search and filter this list" data-testid={testId}>
      {onSearch ? (
        <div className="search">
          <Icon name="search" size={16} />
          <input className="input" type="search" aria-label={searchLabel} placeholder={searchLabel} value={search ?? ""} onChange={(e) => onSearch(e.target.value)} data-testid={`${testId}-search`} />
        </div>
      ) : null}
      {children}
      {onReset ? <button type="button" className="btn btn-sm btn-ghost" onClick={onReset} data-testid={`${testId}-reset`}>Clear filters</button> : null}
      {count ? <span className="muted small" role="status" style={{ marginLeft: "auto" }}>{count}</span> : null}
    </div>
  );
}

/** A labelled choice for FilterRow. */
export function FilterSelect({ label, value, options, onChange, testId }: { label: string; value: string; options: { value: string; label: string }[]; onChange: (v: string) => void; testId?: string }) {
  return (
    <select className="select" aria-label={label} value={value} onChange={(e) => onChange(e.target.value)} data-testid={testId}>
      {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
    </select>
  );
}

export type Column<T> = { id: string; head: string; cell: (row: T) => ReactNode; num?: boolean; /** hidden on a phone */ wide?: boolean };

/** A table with a caption; on a phone every row is a card with the column names in front of the values. The first column is the name of the row. */
export function DataTable<T>({ caption, columns, rows, rowKey, onOpen, openLabel = "Open", none, fits, testId = "table" }: { /** it stands in a narrow box: cards there as well */ fits?: boolean; caption: string; columns: Column<T>[]; rows: T[]; rowKey: (r: T) => string; onOpen?: (r: T) => void; openLabel?: string; none: ReactNode; testId?: string }) {
  if (rows.length === 0) return <div className="card-body">{none}</div>;
  return (
    <div className={fits ? "table-wrap fits" : "table-wrap"}>
      <table className="data-table" data-testid={testId}>
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>
            {columns.map((c) => <th key={c.id} scope="col" className={c.num ? "num" : undefined}>{c.head}</th>)}
            {onOpen ? <th scope="col"><span className="sr-only">{openLabel}</span></th> : null}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={rowKey(r)} data-testid={`${testId}-row`}>
              {columns.map((c, i) =>
                i === 0 ? <th key={c.id} scope="row">{c.cell(r)}</th> : <td key={c.id} data-label={c.head} data-wide={c.wide || undefined} className={c.num ? "num" : undefined}>{c.cell(r)}</td>,
              )}
              {onOpen ? <td className="data-table-open"><button type="button" className="btn btn-sm" onClick={() => onOpen(r)} data-testid={`${testId}-open`}>{openLabel}</button></td> : null}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Details of one record beside the page. The browser keeps the focus inside; Escape and a click beside it close it. */
export function Drawer({ title, subtitle, onClose, children, foot, testId = "drawer" }: { title: string; subtitle?: string; onClose: () => void; children: ReactNode; foot?: ReactNode; testId?: string }) {
  const ref = useRef<HTMLDialogElement>(null);
  useModal(ref);
  return (
    <dialog ref={ref} className="drawer" aria-label={title} onCancel={(e) => { e.preventDefault(); onClose(); }} onClick={(e) => { if (e.target === ref.current) onClose(); }} data-testid={testId}>
      <div className="drawer-head">
        <div><h2>{title}</h2>{subtitle ? <p className="muted small">{subtitle}</p> : null}</div>
        <button type="button" className="btn btn-sm" onClick={onClose} aria-label="Close" data-testid={`${testId}-close`}>✕</button>
      </div>
      <div className="drawer-body">{children}</div>
      {foot ? <div className="drawer-foot">{foot}</div> : null}
    </dialog>
  );
}
