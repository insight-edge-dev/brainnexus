"use client";

/** Shared pieces of the company research (Mission 48, PROPOSED ADR-0089). What was collected is shown as text, never as part of the page. */
import Link from "next/link";
import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import type { CiEvent, CiFact, CiStatus } from "../../contracts/generated";
import { FLAG, HINT, categoryText, factState, happened, kindText, published, safeHref, type CompanyApi } from "../../lib/company-client";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { explainError } from "../../lib/multiclient-client";
import { useAction, type Action } from "../m37/common";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { StateTag } from "../ui/kit";
import { Notice } from "../ui/primitives";
import { SupportDetails } from "../ui/SupportDetails";

/** What every screen gets from the frame: whose research it is and how it stands. */
export interface Ctx {
  api: CompanyApi;
  mode: ApiMode;
  tenant: string;
  brand: string;
  status: CiStatus;
  /** the figures above and beside the screen are read again after an act */
  refresh: () => void;
  every: number;
  /** an account that only reads: it is told so instead of being offered a button that would be refused */
  looksOnly: boolean;
}

export const at = (t: string | null | undefined): string => (t ? formatUtc(t) : "not reported");
export const Muted = ({ children }: { children: ReactNode }) => <p className="small muted" style={{ margin: 0 }}>{children}</p>;

export function Section({ title, note, right, children, testId }: { title: string; note?: ReactNode; right?: ReactNode; children: ReactNode; testId?: string }) {
  return (
    <section className="card" aria-label={title} data-testid={testId}>
      <div className="card-head">
        <div>
          <h2>{title}</h2>
          {note ? <p className="small muted" style={{ margin: 0 }}>{note}</p> : null}
        </div>
        {right}
      </div>
      {children}
    </section>
  );
}

export function Outcome({ a, testId = "company" }: { a: Pick<Action, "done" | "error">; testId?: string }) {
  const e = a.error ? explainError(a.error) : null;
  return (
    <>
      {a.done ? <div role="status" data-testid={`${testId}-done`}><Notice tone="ok">{a.done}</Notice></div> : null}
      {e ? (
        <div className="notice bad" role="alert" data-testid={`${testId}-error`} data-code={e.code}>
          <Icon name="alert" size={16} />
          <div>
            <strong>{HINT[e.code] ?? "This was not done."}</strong> {e.message ? `${e.message[0].toUpperCase()}${e.message.slice(1)}` : null}
            <SupportDetails error={{ error_code: e.code, correlation_id: e.correlationId }} />
          </div>
        </div>
      ) : null}
    </>
  );
}

/** One act at a time; afterwards the screen and the figures of the frame are read again. */
export function useDo(...after: (() => void)[]) {
  const a = useAction();
  const { run } = a;
  const go = async (fn: () => Promise<string | void>) => {
    const ok = await run(fn);
    if (ok) for (const f of after) f();
    return ok;
  };
  return { ...a, go };
}

/** An address that was collected: a link when it is an ordinary web address, else text. It opens beside the page and tells the other site nothing. */
export function Away({ url, children }: { url: string | null; children?: ReactNode }) {
  const href = safeHref(url);
  if (!href) return <span>{children ?? url ?? "not reported"}</span>;
  return <a href={href} target="_blank" rel="noopener noreferrer">{children ?? href}<span className="sr-only"> (opens another website)</span></a>;
}

export function Facts({ items }: { items: readonly (readonly [string, ReactNode] | null)[] }) {
  return (
    <dl className="co-facts">
      {items.map((i) => (i ? <div key={i[0]}><dt>{i[0]}</dt><dd>{i[1] === null || i[1] === "" ? "not reported" : i[1]}</dd></div> : null))}
    </dl>
  );
}

/** A statement with everything a person needs to judge it: the exact words, where they stand and from when they are. */
export function Statement({ f, pick, children }: { f: CiFact | CiEvent; pick?: ReactNode; children?: ReactNode }) {
  const [word, tone] = factState(f.state);
  const full = "fact_id" in f && "discovered_at" in f ? (f as CiFact) : null;
  return (
    <>
      {pick}
      <div className="co-body">
        <div className="row" style={{ gap: "0.5rem", flexWrap: "wrap" }}>
          <strong data-testid="statement-text">{f.statement}</strong>
          {f.synthetic ? <SyntheticLabel /> : null}
        </div>
        <div className="row" style={{ gap: "0.4rem", flexWrap: "wrap" }}>
          <StateTag state={tone}>{word}</StateTag>
          <span className="pill">{kindText(f.kind)}</span>
          {f.subject ? <span className="pill">{f.subject}</span> : null}
          {full?.stale_since ? <StateTag state="old" /> : null}
        </div>
        <blockquote className="co-quote" data-testid="statement-quote">{f.quote}</blockquote>
        <Facts items={[
          ["Source", <Away key="s" url={f.url}>{f.source}</Away>], ["Page", f.page_title], ["Kind of source", categoryText(f.category)], ["Happened", happened(f)], ["Published", published(f)],
          full ? ["Collected", at(full.collected_at)] : null, ["Confidence", `${f.confidence} of 100, by fixed rules`],
          f.also_in.length ? ["Also stands in", `${f.also_in.length} more ${f.also_in.length === 1 ? "place" : "places"}`] : null,
        ]} />
        {full?.held_why ? <Notice tone="warn"><strong>Held back.</strong> {FLAG(full.held_why)}</Notice> : null}
        {full?.stale_why ? <Muted>{full.stale_why}</Muted> : null}
        {children}
      </div>
    </>
  );
}

/** Only the boxes that a person ticks one by one are chosen. */
export function Pick({ id, label, chosen, onChange, disabled }: { id: string; label: string; chosen: readonly string[]; onChange: (ids: string[]) => void; disabled?: boolean }) {
  return <input type="checkbox" aria-label={label} checked={chosen.includes(id)} disabled={disabled} onChange={(e) => onChange(e.target.checked ? [...chosen, id] : chosen.filter((x) => x !== id))} data-testid={`pick-${id}`} />;
}

/** Two states of one figure: a picture, and the table with the same numbers. */
export function Bars({ label, unit, data, lying = false, head = "Year" }: { label: string; /** e.g. "statements" */ unit: string; data: readonly { name: string; value: number }[]; lying?: boolean; head?: string }) {
  const [table, setTable] = useState(false);
  const [on, setOn] = useState<number | null>(null);
  const most = Math.max(1, ...data.map((d) => d.value));
  // drawn as wide as its place, so its words keep their size on a phone
  const [W, setW] = useState(640);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!box.current) return;
    const o = new ResizeObserver(([e]) => setW(Math.max(240, Math.round(e.contentRect.width))));
    o.observe(box.current);
    return () => o.disconnect();
  }, [table]);
  const H = 200, left = 34, low = 24, w = (W - left) / Math.max(1, data.length), bar = Math.min(24, Math.max(2, w - 2));
  const each = Math.ceil(data.length / Math.max(3, Math.floor((W - left) / 60)));
  const move = (e: KeyboardEvent) => {
    const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    setOn((i) => Math.min(data.length - 1, Math.max(0, (i ?? (step > 0 ? -1 : data.length)) + step)));
  };
  return (
    <div data-testid="bars">
      {table ? (
        <div className="table-wrap">
          <table>
            <caption className="sr-only">{label}</caption>
            <thead><tr><th scope="col">{head}</th><th scope="col" className="num">{unit[0].toUpperCase() + unit.slice(1)}</th></tr></thead>
            <tbody>{data.map((d) => <tr key={d.name}><th scope="row">{d.name}</th><td className="num">{d.value}</td></tr>)}</tbody>
          </table>
        </div>
      ) : lying ? (
        <ul className="co-lying" aria-label={label}>
          {data.map((d) => (
            <li key={d.name} title={`${d.name}: ${d.value} ${unit}`}>
              <span className="co-name">{d.name}</span>
              <span className="co-track" aria-hidden="true"><span style={{ width: `${(d.value / most) * 100}%` }} /></span>
              <span className="co-count">{d.value}</span>
            </li>
          ))}
        </ul>
      ) : (
        <div ref={box} className="chart co-bars">
          <svg viewBox={`0 0 ${W} ${H}`} role="img" tabIndex={0} aria-label={`${label}. ${data.map((d) => `${d.name}: ${d.value}`).join(", ")}`} onKeyDown={move} onBlur={() => setOn(null)} onPointerLeave={() => setOn(null)}>
            {[0, most].map((v) => {
              const y = H - low - (v / most) * (H - low - 12);
              return <g key={v}><line className="chart-grid" x1={left} x2={W} y1={y} y2={y} /><text x={left - 6} y={y + 4} textAnchor="end">{v}</text></g>;
            })}
            {data.map((d, i) => {
              const h = (d.value / most) * (H - low - 12), x = left + i * w + (w - bar) / 2, y = H - low - h, r = Math.min(4, bar / 2, h);
              return (
                <g key={d.name}>
                  {h ? <path className="co-bar" data-on={on === i} d={`M${x},${H - low}v${-(h - r)}q0,${-r} ${r},${-r}h${bar - 2 * r}q${r},0 ${r},${r}v${h - r}z`} /> : null}
                  {i % each === 0 ? <text x={x + bar / 2} y={H - 6} textAnchor="middle">{d.name}</text> : null}
                  <rect className="co-hit" x={left + i * w} y={0} width={w} height={H} onPointerEnter={() => setOn(i)} />
                  {on === i && !h ? <circle className="co-bar" cx={x + bar / 2} cy={y} r={3} /> : null}
                </g>
              );
            })}
          </svg>
          {on !== null && data[on] ? <div className="chart-tip" role="status" style={{ left: `${Math.min(78, ((left + on * w) / W) * 100)}%` }}><strong>{data[on].value}</strong> {unit}, {data[on].name}</div> : null}
        </div>
      )}
      <div className="chart-key">
        <span>{unit[0].toUpperCase() + unit.slice(1)}</span>
        <button type="button" className="btn btn-sm btn-ghost" aria-pressed={table} onClick={() => setTable(!table)} data-testid="bars-table">{table ? "Show as chart" : "Show as table"}</button>
      </div>
    </div>
  );
}

/** Words typed into a list search are asked for when the person sends them, not with every letter. */
export function SearchBox({ value, onSearch, label }: { value: string; onSearch: (v: string) => void; label: string }) {
  const [typed, setTyped] = useState(value);
  return (
    <form className="search" onSubmit={(e) => { e.preventDefault(); onSearch(typed.trim()); }}>
      <Icon name="search" size={16} />
      <input className="input" type="search" aria-label={label} placeholder={`${label}, then Enter`} maxLength={200} value={typed} onChange={(e) => { setTyped(e.target.value); if (!e.target.value) onSearch(""); }} data-testid="company-search" />
    </form>
  );
}

/** The neighbour of a screen. The pages of the team are closed for an account that only reads, so nothing leads there. */
export const Next = ({ c, href, children }: { c: Ctx; href: string; children: ReactNode }) => (c.looksOnly ? null : <Link className="btn btn-sm" href={href}>{children}</Link>);

export const LooksOnly = ({ what }: { what: string }) => <Notice><span data-testid="looks-only">Your account reads this page. {what}</span></Notice>;
