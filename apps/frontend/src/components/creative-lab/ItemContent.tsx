"use client";

/**
 * The words and figures of one planned item (Mission 43, operator OP-13/OP-16, beyond RC4): the subject area, the
 * client's own approved copy with its sources, and a small table of figures with their source and date. The backend
 * checks every sentence and number again; nothing here is fetched, estimated or filled in.
 */
import { useId } from "react";
import { BASES, CATEGORIES, emptyCopy, emptyData, SHAPES, UNITS, type RowCopy, type RowData, type BatchRow } from "../../lib/creative-lab-client";

type Patch = (p: Partial<BatchRow>) => void;

function Text({ label, value, onChange, max, rows, hint, type = "text", testId }: { label: string; value: string; onChange: (v: string) => void; max: number; rows?: number; hint?: string; type?: "text" | "date" | "time"; testId?: string }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {rows ? (
        <textarea id={id} className="textarea" style={{ minHeight: 0 }} rows={rows} maxLength={max} value={value} onChange={(e) => onChange(e.target.value)} aria-describedby={hint ? `${id}-h` : undefined} data-testid={testId} />
      ) : (
        <input id={id} className="input" type={type} maxLength={type === "text" ? max : undefined} value={value} onChange={(e) => onChange(e.target.value)} aria-describedby={hint ? `${id}-h` : undefined} data-testid={testId} />
      )}
      {hint ? (
        <span id={`${id}-h`} className="small muted">
          {hint}
        </span>
      ) : null}
    </div>
  );
}

function Pick<T extends string>({ label, value, options, onChange, testId }: { label: string; value: T; options: readonly { value: T; label: string }[]; onChange: (v: T) => void; testId?: string }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select id={id} className="select" value={value} onChange={(e) => onChange(e.target.value as T)} data-testid={testId}>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </div>
  );
}

export function ItemContent({ index, row, needsData, needsCopy, onChange }: { index: number; row: BatchRow; needsData: boolean; needsCopy: boolean; onChange: Patch }) {
  const c = row.copy ?? null;
  const d = row.data ?? null;
  const copy = (p: Partial<RowCopy>) => onChange({ copy: { ...(c ?? emptyCopy()), ...p } });
  const data = (p: Partial<RowData>) => onChange({ data: { ...(d ?? emptyData()), ...p } });
  return (
    <div className="stack" data-testid={`creative-item-content-${index}`}>
      <div className="grid grid-3">
        <Text label="Topic" value={row.topic} max={120} hint="Choose a playbook topic above, or type your own when you supply the words or figures." onChange={(v) => onChange({ topic: v, topicKey: "" })} testId="creative-item-topic" />
        <Pick label="Subject area" value={row.category ?? ""} options={CATEGORIES} onChange={(v) => onChange({ category: v || undefined })} testId="creative-item-category" />
        <div className="stack" style={{ alignSelf: "end", gap: "0.35rem" }}>
          <label className="check-row">
            <input type="checkbox" checked={!!c || needsCopy} disabled={needsCopy} onChange={(e) => onChange({ copy: e.target.checked ? emptyCopy() : undefined })} data-testid="creative-item-own-copy" /> Use our own approved words
          </label>
          <label className="check-row">
            <input type="checkbox" checked={!!d || needsData} disabled={needsData} onChange={(e) => onChange({ data: e.target.checked ? emptyData() : undefined })} data-testid="creative-item-own-data" /> Supply the figures
          </label>
        </div>
      </div>
      {c || needsCopy ? (
        <fieldset className="stack" data-testid="creative-item-copy">
          <legend>Approved words</legend>
          <div className="grid grid-2">
            <Text label="Approval or script reference" value={c?.scriptRef ?? ""} max={120} hint="Where these words were approved, for example a document name." onChange={(v) => copy({ scriptRef: v })} testId="creative-copy-ref" />
            <Text label="Headline" value={c?.headline ?? ""} max={140} onChange={(v) => copy({ headline: v })} testId="creative-copy-headline" />
            <Text label="Main message" value={c?.message ?? ""} max={240} rows={2} onChange={(v) => copy({ message: v })} />
            <Text label="Closing line" value={c?.takeaway ?? ""} max={160} rows={2} onChange={(v) => copy({ takeaway: v })} />
            <Text label="Points" value={c?.points ?? ""} max={1200} rows={4} hint="One per line, up to eight." onChange={(v) => copy({ points: v })} testId="creative-copy-points" />
            <Text label="Sources" value={c?.sources ?? ""} max={300} rows={3} hint="One per line, up to three. They are shown on the page." onChange={(v) => copy({ sources: v })} />
          </div>
        </fieldset>
      ) : null}
      {d || needsData ? (
        <fieldset className="stack" data-testid="creative-item-data">
          <legend>Figures</legend>
          <div className="grid grid-3">
            <Text label="Title" value={d?.title ?? ""} max={70} onChange={(v) => data({ title: v })} testId="creative-data-title" />
            <Text label="What is measured" value={d?.measure ?? ""} max={60} hint="For example: Closing level" onChange={(v) => data({ measure: v })} testId="creative-data-measure" />
            <Pick label="Unit" value={d?.unit ?? "count"} options={UNITS} onChange={(v) => data({ unit: v })} testId="creative-data-unit" />
            <Pick label="Show as" value={d?.shape ?? "compare"} options={SHAPES} onChange={(v) => data({ shape: v })} testId="creative-data-shape" />
            <Pick label="Where the figures come from" value={d?.basis ?? "client_records"} options={BASES} onChange={(v) => data({ basis: v })} testId="creative-data-basis" />
            <Text label="Source name" value={d?.source ?? ""} max={90} hint="Shown on the picture." onChange={(v) => data({ source: v })} testId="creative-data-source" />
            <Text label="Date of the figures" type="date" value={d?.asOf ?? ""} max={10} onChange={(v) => data({ asOf: v })} testId="creative-data-date" />
            <Text label="Time (market data)" type="time" value={d?.asOfTime ?? ""} max={5} onChange={(v) => data({ asOfTime: v })} testId="creative-data-time" />
            <label className="check-row" style={{ alignSelf: "end" }}>
              <input type="checkbox" checked={d?.market ?? false} onChange={(e) => data({ market: e.target.checked })} data-testid="creative-data-market" /> These are market figures
            </label>
          </div>
          <Text
            label="Rows"
            value={d?.rows ?? ""}
            max={1000}
            rows={5}
            hint={(d?.shape ?? "compare") === "snapshot" ? "One per line: name; value; previous value. Two to six rows." : "One per line: name; value. For example: Rent; 18000"}
            onChange={(v) => data({ rows: v })}
            testId="creative-data-rows"
          />
        </fieldset>
      ) : null}
    </div>
  );
}
