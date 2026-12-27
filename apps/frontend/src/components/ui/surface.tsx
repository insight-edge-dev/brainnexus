"use client";

/**
 * The pieces of the Synapse OS surface (Mission 45). Every page builds its overview from these; the look itself is in
 * app/globals.css. They draw only what they are given: without a stored value they say "not measured", never a figure.
 */
import Link from "next/link";
import { useId, useState, type ReactNode } from "react";
import { useNarrow } from "../../lib/use-narrow";
import { linePath, nearest, scaleOf, type Point } from "../../lib/trend";

/** A short choice, for example 1 / 7 / 30 days. */
export function Segments<T extends string>({ label, value, options, onChange, testId }: { label: string; value: T; options: { id: T; label: string; title?: string }[]; onChange: (v: T) => void; testId?: string }) {
  return (
    <div className="segments" role="group" aria-label={label} data-testid={testId}>
      {options.map((o) => (
        <button key={o.id} type="button" aria-pressed={o.id === value} title={o.title} onClick={() => onChange(o.id)} data-testid={testId ? `${testId}-${o.id}` : undefined}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export type Trend = { direction: "up" | "down" | "flat"; text: string };

/** One headline figure with its change and its small line. `value` null = not measured. */
export function Headline({ label, value, trend, note, series, href, testId }: { label: string; value: string | null; trend?: Trend | null; note?: string; series?: (number | null)[]; href?: string; testId?: string }) {
  const body = (
    <>
      <span className="kpi-label">{label}</span>
      <span className="kpi-value">{value ?? <span className="muted">—</span>}</span>
      <span className="kpi-note">
        {value === null ? "Not measured yet" : trend ? <span className={`trend-${trend.direction}`}>{trend.direction === "up" ? "▲ " : trend.direction === "down" ? "▼ " : ""}{trend.text}</span> : null}
        {note ? <>{value === null || trend ? " · " : ""}{note}</> : null}
      </span>
      {series && series.filter((v) => v !== null).length > 1 ? <Sparkline values={series} /> : null}
    </>
  );
  return href ? (
    <Link className="card kpi is-interactive" href={href} data-testid={testId} data-measured={value !== null} style={{ color: "inherit", textDecoration: "none" }}>{body}</Link>
  ) : (
    <div className="card kpi" data-testid={testId} data-measured={value !== null}>{body}</div>
  );
}

/** Decoration beside a figure that is written out; days without a value are gaps. */
export function Sparkline({ values }: { values: (number | null)[] }) {
  const id = useId();
  const s = scaleOf(values.map((y, i) => ({ x: i, y })), 100, 30);
  return (
    <svg className="spark" viewBox="0 0 100 30" preserveAspectRatio="none" aria-hidden="true" focusable="false">
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="var(--accent)" stopOpacity="0.28" /><stop offset="1" stopColor="var(--accent)" stopOpacity="0" /></linearGradient>
      </defs>
      {s.areas.map((d, i) => <path key={i} d={d} fill={`url(#${id})`} />)}
      <path className="chart-line" d={linePath(s.points)} />
    </svg>
  );
}

/** Values over time with the period before as a dashed line. Hover, touch and arrow keys read a day; the table says the same. */
export function TrendChart({ label, now, before, days, unit, empty, step = "Day" }: { label: string; now: (number | null)[]; before?: (number | null)[]; days: string[]; unit?: string; empty?: ReactNode; /** what one point stands for */ step?: "Hour" | "Day" | "Week" | "Part of the video" }) {
  const [at, setAt] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const measured = now.some((v) => v !== null);
  if (!measured) return <div className="empty" data-testid="trend-empty">{empty ?? <p>Not measured yet for this period.</p>}</div>;
  const W = 600, H = 170;
  const top = Math.max(1, ...[...now, ...(before ?? [])].map((v) => v ?? 0));
  const pts = (v: (number | null)[]): Point[] => v.map((y, i) => ({ x: i, y }));
  const a = scaleOf(pts(now), W, H, { min: 0, max: top, count: days.length });
  const b = before ? scaleOf(pts(before), W, H, { min: 0, max: top, count: days.length }) : null;
  const x = (i: number) => (days.length > 1 ? (i / (days.length - 1)) * W : W / 2);
  const say = (v: number | null | undefined) => (v === null || v === undefined ? "not measured" : `${v.toLocaleString("en")}${unit ? ` ${unit}` : ""}`);
  // a value without a neighbour makes no line: it stands as a point, and the only one of the chart with its value beside it
  const alone = now.flatMap((v, i) => (v !== null && (now[i - 1] ?? null) === null && (now[i + 1] ?? null) === null ? [{ i, v }] : []));
  const only = now.filter((v) => v !== null).length === 1;
  const move = (d: number) => setAt((i) => Math.min(days.length - 1, Math.max(0, (i ?? (d > 0 ? -1 : days.length)) + d)));
  return (
    <div data-testid="trend">
      {table ? (
        <div className="table-wrap">
          <table>
            <caption>{label}</caption>
            <thead><tr><th scope="col">{step}</th><th scope="col" className="num">{step === "Part of the video" ? "Views" : "This period"}</th>{before ? <th scope="col" className="num">Period before</th> : null}</tr></thead>
            <tbody>{days.map((d, i) => <tr key={d}><th scope="row">{d}</th><td className="num">{say(now[i])}</td>{before ? <td className="num">{say(before[i])}</td> : null}</tr>)}</tbody>
          </table>
        </div>
      ) : (
        <div
          className="chart" role="img" tabIndex={0}
          aria-label={`${label}. ${days[0]} to ${days[days.length - 1]}. ${only ? `Only ${days[alone[0].i]} is known: ${say(alone[0].v)}. ` : ""}${at === null ? `Use the arrow keys to read ${step === "Hour" ? "an" : "a"} ${step.toLowerCase()}.` : `${days[at]}: ${say(now[at])}`}`}
          onKeyDown={(e) => { if (e.key === "ArrowRight") move(1); else if (e.key === "ArrowLeft") move(-1); else return; e.preventDefault(); }}
          onPointerMove={(e) => { const r = e.currentTarget.getBoundingClientRect(); setAt(nearest((e.clientX - r.left) / r.width, days.length)); }}
          onPointerLeave={() => setAt(null)} onBlur={() => setAt(null)}
        >
          <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true" style={{ height: H }}>
            {[0, 1, 2, 3, 4].map((i) => <line key={i} className="chart-grid" x1="0" x2={W} y1={(H * i) / 4} y2={(H * i) / 4} />)}
            {a.areas.map((d, i) => <path key={i} d={d} fill="var(--accent-soft)" />)}
            {b ? <path className="chart-before" d={linePath(b.points)} /> : null}
            <path className="chart-line" d={linePath(a.points)} />
            {at !== null ? <line x1={x(at)} x2={x(at)} y1="0" y2={H} stroke="var(--ink-3)" strokeWidth="1" vectorEffect="non-scaling-stroke" /> : null}
          </svg>
          {alone.map(({ i, v }) => (
            <span key={i} data-testid="trend-point" aria-hidden="true" style={{ position: "absolute", left: `${(x(i) / W) * 100}%`, top: H - (v / top) * H, width: 0, height: 0, pointerEvents: "none" }}>
              <i style={{ position: "absolute", left: x(i) === 0 ? 0 : x(i) === W ? -10 : -5, top: v === top ? 0 : -5, width: 10, height: 10, borderRadius: "50%", background: "var(--accent)" }} />
              {only && at === null ? (
                <span className="small" style={{ position: "absolute", top: v === top ? -4 : v / top < 0.15 ? -22 : -9, whiteSpace: "nowrap", ...(i > (days.length - 1) / 2 ? { right: 16 } : { left: 16 }) }}>
                  <strong>{say(v)}</strong> <span className="muted">{days[i]}</span>
                </span>
              ) : null}
            </span>
          ))}
          {at !== null ? (
            <div className="chart-tip" style={at > days.length / 2 ? { right: `${100 - (x(at) / W) * 100 + 2}%` } : { left: `${(x(at) / W) * 100 + 2}%` }}>
              <strong>{days[at]}</strong><br />{say(now[at])}{before ? <><br /><span className="muted">before: {say(before[at])}</span></> : null}
            </div>
          ) : null}
        </div>
      )}
      <div className="chart-key">
        {before ? <span className="is-before"><i aria-hidden="true" />Period before</span> : null}
        <span><i aria-hidden="true" />{step === "Part of the video" ? "Highest" : "This period, highest"} {say(Math.max(...now.map((v) => v ?? 0)))}</span>
        <button type="button" className="btn btn-sm btn-ghost" aria-pressed={table} onClick={() => setTable(!table)} data-testid="trend-table">{table ? "Show as chart" : "Show as table"}</button>
      </div>
    </div>
  );
}

export type Level = "critical" | "high" | "normal";
const LEVEL: Record<Level, { word: string; tone: string }> = { critical: { word: "Urgent", tone: "bad" }, high: { word: "Important", tone: "warn" }, normal: { word: "Normal", tone: "" } };

/** Something that waits for a person. Its importance is the left edge and a word, never the colour alone. */
export function PriorityItem({ level, title, children, actions, state, testId }: { level: Level; title: ReactNode; children?: ReactNode; actions?: ReactNode; state?: string; testId?: string }) {
  const l = LEVEL[level];
  return (
    <div className="priority" data-level={level} data-testid={testId}>
      <div className="priority-title">
        <span className={`pill ${l.tone}`}>{l.word}</span>
        <strong>{title}</strong>
        {state ? <span className="pill">{state}</span> : null}
      </div>
      {children ? <p>{children}</p> : null}
      {actions ? <div className="btn-row">{actions}</div> : null}
    </div>
  );
}

/** One line of what is going on now, with a link to the place where it is handled. */
export function PulseStrip({ items, href, link, testId }: { items: { value: number | null; label: string; warn?: boolean }[]; href: string; link: string; testId?: string }) {
  return (
    <div className="pulse" data-testid={testId}>
      {items.map((i) => <span key={i.label} className={i.warn && i.value ? "is-warn" : ""}><strong>{i.value ?? "—"}</strong> {i.label}</span>)}
      <Link href={href}>{link}</Link>
    </div>
  );
}

/** Several figures in one low row, each with the small line that explains it. */
export function FigureStrip({ items, testId }: { items: { id: string; value: ReactNode; label: string; note?: string; warn?: boolean; testId?: string }[]; testId?: string }) {
  return (
    <dl className="figure-strip" data-testid={testId}>
      {items.map((i) => (
        <div key={i.id} data-testid={i.testId} className={i.warn ? "is-warn" : undefined}>
          <dt>{i.label}</dt>
          <dd><strong className="kpi-value">{i.value}</strong>{i.note ? <span>{i.note}</span> : null}</dd>
        </div>
      ))}
    </dl>
  );
}

export type Channel = { id: string; label: string; short: string; tone: "ok" | "warn" | "bad" | "off"; active: number; note: string };

/**
 * The live map: the brand or the platform in the middle, its channels around it. A light travels along a line only while
 * something really runs there. The buttons below say the same in words and open the channel. On a phone it is folded.
 */
export function UniverseMap({ title, subtitle, center, channels, onOpen, badge, none = "No channel is set up yet." }: { title: string; subtitle: string; center: string; channels: Channel[]; onOpen: (id: string) => void; badge?: ReactNode; none?: string }) {
  const W = 520, H = 310, cx = W / 2, cy = H * 0.47, rx = 182, ry = 105;
  const at = (i: number) => { const a = -Math.PI / 2 + (i * 2 * Math.PI) / Math.max(1, channels.length); return { x: Math.round(cx + rx * Math.cos(a)), y: Math.round(cy + ry * Math.sin(a)) }; };
  const narrow = useNarrow();
  const busy = channels.filter((c) => c.active > 0).length;
  const body = (
    <>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={channels.map((c) => `${c.label}: ${c.note}`).join(". ") || none}>
        <defs><radialGradient id="universe-glow"><stop offset="0" stopColor="var(--accent-text)" stopOpacity="0.55" /><stop offset="0.4" stopColor="var(--map-ring)" stopOpacity="0.2" /><stop offset="1" stopColor="var(--map-ring)" stopOpacity="0" /></radialGradient></defs>
        {[1, 2, 3].map((k) => <ellipse key={k} className="universe-ring" cx={cx} cy={cy} rx={(rx * k) / 3} ry={(ry * k) / 3} opacity={0.12 + k * 0.035} />)}
        <circle cx={cx} cy={cy} r="82" fill="url(#universe-glow)" />
        {channels.map((c, i) => { const p = at(i); return <g key={c.id}><path className="universe-link" data-on={c.active > 0} d={`M${cx} ${cy}L${p.x} ${p.y}`} />{c.active > 0 ? <circle className="universe-pulse" r="2.8" style={{ offsetPath: `path("M${cx} ${cy}L${p.x} ${p.y}")` }} /> : null}</g>; })}
        {channels.map((c, i) => { const p = at(i); return <g key={c.id} className="universe-node" data-tone={c.tone} style={{ cursor: "pointer" }} onClick={() => onOpen(c.id)}><circle cx={p.x} cy={p.y} r="17" /><text x={p.x} y={p.y + 0.5} fontWeight="700" style={{ fontSize: 10 }}>{c.short}</text><text x={p.x} y={p.y < cy - 60 ? p.y - 27 : p.y + 28}>{c.label}</text></g>; })}
        <circle cx={cx} cy={cy} r="31" fill="var(--map-node)" stroke="var(--accent-text)" strokeWidth="1.5" /><text x={cx} y={cy + 0.5} fontWeight="700">{center}</text>
      </svg>
      <div className="universe-chips">
        {channels.map((c) => <button key={c.id} type="button" className="btn btn-sm btn-ghost" onClick={() => onOpen(c.id)} data-testid={`universe-${c.id}`}><span className={`dot ${c.tone === "off" ? "idle" : c.tone}`} aria-hidden="true" />{c.label}<span className="muted">{c.note}</span></button>)}
        {channels.length === 0 ? <p className="muted">{none}</p> : null}
      </div>
    </>
  );
  return narrow ? (
    <details className="card universe fold" data-testid="universe">
      <summary>{title} <span className="muted small">{busy ? `something is being made on ${busy} ${busy === 1 ? "channel" : "channels"}` : "nothing is being made now"}</span></summary>
      {body}
    </details>
  ) : (
    <section className="card universe" data-testid="universe" aria-label={title}>
      <div className="card-head"><div><h2>{title}</h2><p>{subtitle}</p></div>{badge}</div>
      {body}
    </section>
  );
}
