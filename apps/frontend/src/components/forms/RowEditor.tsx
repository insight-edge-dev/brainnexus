"use client";

/**
 * Structured row editor shared by the Batch 5 submission forms (W02 records, W03 signals, W16 observations,
 * W17 events, W29 allocation weights, W30 operations). Every cell is a labelled control; values stay strings
 * (an empty cell is "missing", never coerced to 0) and the form converts rows into the request body.
 * The editor only edits local state: it never submits, approves or activates anything.
 */
import { useId } from "react";
import { humanize } from "../../lib/format";
import { practiceText } from "../../lib/plain-text";

export type CellValue = string | boolean;
export type Row = Record<string, CellValue>;

export interface FieldSpec {
  key: string;
  label: string;
  kind: "text" | "number" | "select" | "checkbox";
  options?: readonly string[];
  maxLength?: number;
  /** Shown under the label; e.g. "blank = missing". */
  hint?: string;
}

export function RowEditor({
  title,
  noun,
  fields,
  rows,
  onChange,
  makeRow,
  max,
  min = 0,
  disabled,
  testId,
}: {
  title: string;
  noun: string;
  fields: readonly FieldSpec[];
  rows: Row[];
  onChange: (rows: Row[]) => void;
  makeRow: (index: number) => Row;
  max: number;
  min?: number;
  disabled?: boolean;
  testId: string;
}) {
  const id = useId();
  const set = (i: number, key: string, v: CellValue) => onChange(rows.map((r, j) => (j === i ? { ...r, [key]: v } : r)));
  return (
    <fieldset className="stack" data-testid={testId} data-rows={rows.length} style={{ border: 0, padding: 0, margin: 0 }}>
      <legend className="cell-title">
        {title} ({rows.length}/{max})
      </legend>
      {rows.map((r, i) => (
        <div key={i} className="card" data-testid={`${testId}-row`} style={{ padding: "0.6rem" }}>
          <div className="form-grid">
            {fields.map((f) => {
              const fid = `${id}-${i}-${f.key}`;
              const label = `${noun} ${i + 1}: ${f.label}`;
              const v = r[f.key];
              if (f.kind === "checkbox") {
                return (
                  <div className="field" key={f.key}>
                    <label htmlFor={fid}>
                      <input id={fid} type="checkbox" checked={v === true} disabled={disabled} onChange={(e) => set(i, f.key, e.target.checked)} data-field={f.key} /> {label}
                    </label>
                  </div>
                );
              }
              return (
                <div className="field" key={f.key}>
                  <label htmlFor={fid}>
                    {label}
                    {f.hint ? <span className="cell-sub"> ({f.hint})</span> : null}
                  </label>
                  {f.kind === "select" ? (
                    <select id={fid} className="select" value={String(v ?? "")} disabled={disabled} onChange={(e) => set(i, f.key, e.target.value)} data-field={f.key}>
                      {(f.options ?? []).map((o) => (
                        <option key={o} value={o}>
                          {o === "" ? "(none)" : /[a-z]_|^synthetic$/.test(o) ? humanize(practiceText(o)) : o}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      id={fid}
                      className="input"
                      inputMode={f.kind === "number" ? "decimal" : undefined}
                      maxLength={f.maxLength ?? 300}
                      value={String(v ?? "")}
                      disabled={disabled}
                      onChange={(e) => set(i, f.key, e.target.value)}
                      data-field={f.key}
                    />
                  )}
                </div>
              );
            })}
          </div>
          <div className="btn-row">
            <button type="button" className="btn btn-sm" disabled={disabled || rows.length <= min} onClick={() => onChange(rows.filter((_, j) => j !== i))} aria-label={`Remove ${noun.toLowerCase()} ${i + 1}`}>
              Remove
            </button>
          </div>
        </div>
      ))}
      <div className="btn-row">
        <button type="button" className="btn btn-sm" disabled={disabled || rows.length >= max} onClick={() => onChange([...rows, makeRow(rows.length)])} data-testid={`${testId}-add`}>
          Add {noun.toLowerCase()}
        </button>
      </div>
    </fieldset>
  );
}

/** Text cell value, trimmed ("" when absent). */
export function cell(r: Row, key: string): string {
  const v = r[key];
  return typeof v === "string" ? v.trim() : "";
}

/** Optional text: "" becomes null (never an empty string on the wire). */
export function optCell(r: Row, key: string): string | null {
  const v = cell(r, key);
  return v === "" ? null : v;
}
