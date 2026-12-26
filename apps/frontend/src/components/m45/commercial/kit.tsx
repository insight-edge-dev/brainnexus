"use client";

/** What the commercial pages share (Mission 45): a table, a dialog that asks for typed values, and the frame of a page. */
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import type { ApiMode } from "../../../lib/mode";
import { useSandbox } from "../../../lib/use-sandbox";
import { ActionError, ConnectedOnly } from "../../m37/common";
import { Notice, PageHeader } from "../../ui/primitives";
import { ResourceGate } from "../../ui/resource";

export type Values = Record<string, string>;

export interface Ask {
  name: string;
  label: string;
  kind?: "text" | "area" | "number" | "date" | "datetime" | "select" | "check";
  options?: readonly (readonly [value: string, label: string])[];
  hint?: string;
  optional?: boolean;
  wide?: boolean;
  max?: number;
  /** a sentence when the value cannot be used, else null; an empty optional field is never asked */
  check?: (value: string, all: Values) => string | null;
  /** shown only while this is true */
  when?: (all: Values) => boolean;
}

export const REASON: Ask = { name: "reason", label: "Reason (it is recorded)", kind: "area", wide: true, max: 500, check: (v) => (v.trim().length < 5 ? "Write at least 5 characters." : null) };
export const PERSON: Ask = { name: "person_name", label: "Name of the person who decides", max: 120, check: (v) => (v.trim().length < 3 ? "Write the full name." : null) };

function problem(f: Ask, all: Values): string | null {
  const v = all[f.name] ?? "";
  if (f.kind === "check") return !f.optional && v !== "yes" ? "Please confirm." : null;
  if (!v.trim()) return f.optional ? null : "Please fill this in.";
  return f.check?.(v, all) ?? null;
}

/** Values are typed in a dialog; a refusal of the server stays readable in it and nothing that was typed is lost. */
export function AskDialog({
  title,
  asks,
  initial = {},
  confirmLabel,
  tone = "primary",
  testId,
  onClose,
  onSubmit,
  check,
  children,
}: {
  title: string;
  asks: Ask[];
  initial?: Values;
  confirmLabel: string;
  tone?: "primary" | "danger";
  testId: string;
  onClose: () => void;
  onSubmit: (v: Values) => Promise<void>;
  /** a sentence when the values do not fit each other */
  check?: (v: Values) => string | null;
  children?: ReactNode | ((v: Values, set: (name: string, value: string) => void) => ReactNode);
}) {
  const id = useId();
  const ref = useRef<HTMLDialogElement>(null);
  const [v, setV] = useState<Values>(() => ({ ...Object.fromEntries(asks.map((f) => [f.name, f.kind === "select" ? (f.options?.[0]?.[0] ?? "") : ""])), ...initial }));
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    const d = ref.current;
    if (d && !d.open) d.showModal();
    return () => {
      if (d?.open) d.close();
    };
  }, []);
  const set = (name: string, value: string) => setV((x) => ({ ...x, [name]: value }));
  const shown = asks.filter((f) => !f.when || f.when(v));
  const wrong = Object.fromEntries(shown.map((f) => [f.name, problem(f, v)]));
  const whole = check?.(v) ?? null;
  const bad = shown.some((f) => wrong[f.name]) || !!whole;
  async function send() {
    setTouched(true);
    if (bad || busy) return;
    setBusy(true);
    setError(null);
    try {
      await onSubmit(v);
      onClose();
    } catch (e) {
      setError(e);
      setBusy(false);
    }
  }
  return (
    <dialog
      ref={ref}
      className="modal"
      aria-labelledby={`${id}-t`}
      data-testid={testId}
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) onClose();
      }}
    >
      <form
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          void send();
        }}
      >
        <div className="modal-head">
          <h2 id={`${id}-t`}>{title}</h2>
        </div>
        <div className="modal-body stack">
          {typeof children === "function" ? children(v, set) : children}
          <div className="form-grid">
            {shown.map((f) => {
              const fid = `${id}-${f.name}`;
              const w = touched ? wrong[f.name] : null;
              const common = { id: fid, "data-testid": `${testId}-${f.name}`, "aria-invalid": w ? true : undefined, "aria-describedby": w || f.hint ? `${fid}-h` : undefined, disabled: busy };
              const note = (
                <span id={`${fid}-h`} className="field-hint" data-testid={w ? `${testId}-${f.name}-wrong` : undefined} style={w ? { color: "var(--danger)" } : undefined}>
                  {w ?? f.hint}
                </span>
              );
              if (f.kind === "check")
                return (
                  <div key={f.name} className="field span-2">
                    <label className="check-row" htmlFor={fid}>
                      <input type="checkbox" {...common} checked={v[f.name] === "yes"} onChange={(e) => set(f.name, e.target.checked ? "yes" : "")} /> {f.label}
                    </label>
                    {w || f.hint ? note : null}
                  </div>
                );
              return (
                <div key={f.name} className={`field${f.wide || f.kind === "area" ? " span-2" : ""}`}>
                  <label htmlFor={fid}>
                    {f.label}
                    {f.optional ? <span className="muted"> (optional)</span> : null}
                  </label>
                  {f.kind === "select" ? (
                    <select {...common} className="select" value={v[f.name] ?? ""} onChange={(e) => set(f.name, e.target.value)}>
                      {(f.options ?? []).map(([value, label]) => (
                        <option key={value} value={value}>
                          {label}
                        </option>
                      ))}
                    </select>
                  ) : f.kind === "area" ? (
                    <textarea {...common} className="textarea" maxLength={f.max ?? 2000} value={v[f.name] ?? ""} onChange={(e) => set(f.name, e.target.value)} />
                  ) : (
                    <input
                      {...common}
                      className="input"
                      type={f.kind === "date" ? "date" : f.kind === "datetime" ? "datetime-local" : "text"}
                      inputMode={f.kind === "number" ? "decimal" : undefined}
                      maxLength={f.max ?? 300}
                      autoComplete="off"
                      value={v[f.name] ?? ""}
                      onChange={(e) => set(f.name, e.target.value)}
                    />
                  )}
                  {w || f.hint ? note : null}
                </div>
              );
            })}
          </div>
          {touched && whole ? <Notice tone="warn">{whole}</Notice> : null}
          {error ? <ActionError error={error} testId={`${testId}-error`} /> : null}
        </div>
        <div className="modal-foot">
          <button type="button" className="btn" onClick={onClose} disabled={busy} data-testid={`${testId}-cancel`}>
            Cancel
          </button>
          <button type="submit" className={`btn btn-${tone}`} disabled={busy} data-testid={`${testId}-submit`}>
            {busy ? "Working…" : confirmLabel}
          </button>
        </div>
      </form>
    </dialog>
  );
}

export interface Row {
  key: string;
  cells: ReactNode[];
  data?: Record<string, string>;
}

/** The shared table (ui/kit) for rows that are put together by hand: on a phone every row is a card. */
export function DataTable({ head, rows, testId, caption, empty = "Nothing here yet." }: { head: string[]; rows: Row[]; testId: string; caption: string; empty?: ReactNode }) {
  if (!rows.length)
    return (
      <p className="card-body muted" data-testid={`${testId}-empty`}>
        {empty}
      </p>
    );
  return (
    <div className="table-wrap">
      <table className="data-table" data-testid={testId}>
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>
            {head.map((h, i) => (
              <th key={i} scope="col">
                {h || <span className="sr-only">Actions</span>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key} data-testid={`${testId}-row`} data-key={r.key} {...Object.fromEntries(Object.entries(r.data ?? {}).map(([k, v]) => [`data-${k}`, v]))}>
              {r.cells.map((x, i) =>
                i === 0 ? (
                  <th key={i} scope="row">
                    {x}
                  </th>
                ) : (
                  <td key={i} data-label={head[i] || undefined}>
                    {/* one box: on a phone the name of the column stands on the left, the value on the right */}
                    <div>{x}</div>
                  </td>
                ),
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Card({ title, note, actions, children, testId }: { title: string; note?: ReactNode; actions?: ReactNode; children?: ReactNode; testId?: string }) {
  const id = useId();
  return (
    <section className="card mt-2" aria-labelledby={id} data-testid={testId}>
      <div className="card-head">
        <div>
          <h2 id={id}>{title}</h2>
          {note ? <p>{note}</p> : null}
        </div>
        {actions ? <div className="btn-row">{actions}</div> : null}
      </div>
      {children}
    </section>
  );
}

export function Example({ on }: { on: boolean }) {
  return on ? (
    <span className="badge badge-warn" data-testid="example">
      Example
    </span>
  ) : null;
}

/** One page: header, "only when connected", loading, error, and then the content with the way to replace what is shown. */
export function CommercialPage<T>({
  mode,
  eyebrow,
  title,
  subtitle,
  actions,
  load,
  loadingLabel,
  children,
}: {
  mode: ApiMode;
  eyebrow: string;
  title: string;
  subtitle: ReactNode;
  actions?: ReactNode;
  /** stable between renders (useCallback or a module constant) */
  load: () => Promise<T>;
  loadingLabel: string;
  children: (data: T, put: (next: T) => void, refresh: () => void) => ReactNode;
}) {
  const r = useSandbox<T>(mode, load);
  const [newer, setNewer] = useState<{ from: T | null; data: T } | null>(null);
  const header = <PageHeader eyebrow={eyebrow} title={title} subtitle={subtitle} actions={actions} />;
  if (mode === "offline-demo")
    return (
      <>
        {header}
        <ConnectedOnly what={title} />
      </>
    );
  // the answer of an action is the newest state; it counts until the page reads again
  const data = newer && newer.from === r.state.data ? newer.data : r.state.data;
  return (
    <ResourceGate resources={[{ state: r.state, retry: r.refresh }]} header={header} loadingLabel={loadingLabel}>
      {() => (
        <>
          {header}
          {children(data as T, (next) => setNewer({ from: r.state.data, data: next }), r.refresh)}
        </>
      )}
    </ResourceGate>
  );
}

export function SwitchedOff() {
  return (
    <Notice tone="info">
      <span data-testid="switched-off">
        <strong>Selling is switched off.</strong> Credits and limits count for real inside the application. Documents and payments are simulated: nobody is charged and nothing is sent to a client.
      </span>
    </Notice>
  );
}
