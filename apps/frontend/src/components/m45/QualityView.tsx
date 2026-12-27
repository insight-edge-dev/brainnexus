"use client";

/**
 * Mission 45 (T12): people rate finished pieces without seeing who made them, what others gave or what the automatic checks said.
 * Averages and the agreement between people follow after the own rating. A limit is set by a named person; without one, none applies.
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { CalibrationType, CalibrationView, Criterion, ToRate } from "../../contracts/generated";
import { contentHref, contentMediaUrl } from "../../lib/content-client";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { qualityApi } from "../../lib/passport-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ConnectedOnly, RoleNote, ScopeBar, useAction, useWorkspaceScope, type Action } from "../m37/common";
import { SectionGate } from "../m41/common";
import { NoBrandInScope } from "../m41ld/common";
import { FeedbackOverview } from "./FeedbackPanel";
import { EmptyState, Notice, PageHeader } from "../ui/primitives";

type Run = (fn: () => Promise<unknown>, done: string, after?: () => void) => void;
const SCORES = [1, 2, 3, 4, 5];

export function QualityView({ mode }: { mode: ApiMode }) {
  return (
    <>
      <PageHeader eyebrow="Content" title="Quality" subtitle="What people think of the finished pieces, and the limits a person sets. The computer never rates or sets a limit here." />
      {mode === "connected-sandbox" ? <Quality mode={mode} /> : <ConnectedOnly what="This page" />}
    </>
  );
}

function Quality({ mode }: { mode: ApiMode }) {
  const scope = useWorkspaceScope(mode);
  const { settled, brandId, tenantParam } = scope;
  const load = useCallback(() => (settled && brandId ? qualityApi.view(brandId, tenantParam) : new Promise<CalibrationView>(() => {})), [settled, brandId, tenantParam]);
  const s = useSandbox<CalibrationView>(mode, load);
  const a = useAction();
  const run: Run = (fn, done, after) =>
    void a
      .run(async () => {
        await fn();
        s.refresh();
        return done;
      })
      .then((ok) => {
        if (ok) after?.();
      });
  return (
    <div className="stack" data-testid="quality">
      <ScopeBar scope={scope} />
      <ActionStatus a={a} testId="quality-action" />
      {settled && !brandId ? <NoBrandInScope scope={scope} testId="quality-no-brand" /> : (
        <SectionGate state={s.state} retry={s.retry} what="Quality" testId="quality-state">
          {(d) => (
            <>
              <RateSection d={d} tenant={tenantParam} a={a} run={run} />
              <Results d={d} tenant={tenantParam} />
              <FeedbackOverview mode={mode} brandId={d.brand_id} tenant={tenantParam} />
              <Rubrics d={d} a={a} run={run} />
              <Limits d={d} a={a} run={run} />
              <Examples d={d} a={a} run={run} />
            </>
          )}
        </SectionGate>
      )}
    </div>
  );
}

// ---- rating ----------------------------------------------------------------------------------------------------------------------
function RateSection({ d, tenant, a, run }: { d: CalibrationView; tenant: string | null; a: Action; run: Run }) {
  const next = d.to_rate[0];
  const type = next ? d.types.find((t) => t.content_type === next.content_type) : undefined;
  return (
    <section className="card" data-testid="quality-rate" aria-labelledby="quality-rate-h">
      <div className="card-head">
        <h2 id="quality-rate-h">Rate a piece</h2>
        <span className="small muted">{d.to_rate.length ? `${d.to_rate.length} waiting for you` : "Nothing waits for you"}</span>
      </div>
      <div className="card-body stack">
        {!d.can_rate ? (
          <RoleNote reason={d.why_not_rate} testId="quality-rate-why" />
        ) : next && type?.rubric ? (
          <RateForm key={next.piece_sha256} x={next} criteria={type.rubric.criteria} label={type.label} tenant={tenant} brand={d.brand_id} a={a} run={run} examples={d.examples.filter((e) => e.content_type === next.content_type)} />
        ) : (
          <EmptyState title="No piece to rate" testId="quality-rate-empty">
            {d.types.some((t) => t.rubric) ? "You have rated everything you can. Pieces you asked for yourself are rated by others." : "Nobody has adopted a list for this kind of content yet. Adopt one below under “What people look at”; then pieces can be rated."}
          </EmptyState>
        )}
      </div>
    </section>
  );
}

function RateForm({ x, criteria, label, tenant, brand, a, run, examples }: { x: ToRate; criteria: Criterion[]; label: string; tenant: string | null; brand: string; a: Action; run: Run; examples: CalibrationView["examples"] }) {
  const id = useId();
  const [scores, setScores] = useState<Record<string, number>>({});
  const [promise, setPromise] = useState<boolean | null>(null);
  const [use, setUse] = useState<boolean | null>(null);
  const [note, setNote] = useState("");
  const ready = criteria.every((c) => scores[c.key]) && promise !== null && use !== null;
  const yesNo = (name: string, legend: string, value: boolean | null, set: (v: boolean) => void) => (
    <fieldset className="row small" style={{ border: 0, padding: 0, margin: 0, gap: "0.75rem", flexWrap: "wrap" }}>
      <legend className="small" style={{ fontWeight: 600 }}>{legend}</legend>
      {[true, false].map((v) => (
        <label key={String(v)} className="row" style={{ gap: "0.3rem" }}>
          <input type="radio" name={`${id}-${name}`} checked={value === v} onChange={() => set(v)} data-testid={`rate-${name}-${v ? "yes" : "no"}`} /> {v ? "Yes" : "No"}
        </label>
      ))}
    </fieldset>
  );
  return (
    <form
      className="stack"
      data-testid="rate-form"
      data-content-id={x.content_id}
      onSubmit={(e) => {
        e.preventDefault();
        if (ready) run(() => qualityApi.rate({ brand_id: brand, content_id: x.content_id, piece_sha256: x.piece_sha256, scores, promise_kept: promise === true, use_it: use === true, note: note.trim() || null }), "Thank you. Your rating is stored; you find the result below.");
      }}
    >
      <p style={{ margin: 0 }}>
        <strong data-testid="rate-title">{x.title}</strong> <span className="small muted">{label}</span>
      </p>
      {x.practice ? <Notice tone="warn">This is sample content of a practice run. Its rating says nothing about real pieces.</Notice> : null}
      <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: "0.75rem" }}>
        {x.files.map((f, i) => {
          const url = contentMediaUrl(x.content_id, f.sha256, "preview", tenant);
          if (!url) return null;
          if (f.mime_type?.startsWith("video/")) return <video key={f.sha256} src={url} controls preload="metadata" style={{ width: "100%", maxHeight: 480 }} aria-label={`File ${i + 1} of the piece`} />;
          // eslint-disable-next-line @next/next/no-img-element
          return f.mime_type?.startsWith("image/") ? <img key={f.sha256} src={url} alt={`File ${i + 1} of the piece`} style={{ width: "100%", borderRadius: 8 }} /> : null;
        })}
      </div>
      {x.text ? <p className="small" style={{ whiteSpace: "pre-wrap", margin: 0 }}>{x.text}</p> : null}
      {examples.length ? (
        <details>
          <summary className="small">Examples your team chose ({examples.length})</summary>
          <ul className="small">
            {examples.map((e) => (
              <li key={e.example_id}>
                <Link href={contentHref(e.content_id, tenant)}>{e.title}</Link>: {e.label === "good" ? "good" : "not good"}, because {e.why}
              </li>
            ))}
          </ul>
        </details>
      ) : null}
      {criteria.map((c) => (
        <fieldset key={c.key} style={{ border: 0, padding: 0, margin: 0 }} data-testid="rate-point" data-key={c.key}>
          <legend className="small">
            <strong>{c.label}.</strong> {c.question}
          </legend>
          <div className="row small" style={{ gap: "0.75rem", flexWrap: "wrap" }}>
            <span className="muted">{c.low}</span>
            {SCORES.map((n) => (
              <label key={n} className="row" style={{ gap: "0.25rem" }}>
                <input type="radio" name={`${id}-${c.key}`} checked={scores[c.key] === n} onChange={() => setScores({ ...scores, [c.key]: n })} data-testid={`rate-${c.key}-${n}`} /> {n}
              </label>
            ))}
            <span className="muted">{c.high}</span>
          </div>
        </fieldset>
      ))}
      {yesNo("promise", "Does the piece keep what its title promises?", promise, setPromise)}
      {yesNo("use", "Would you post it as it is?", use, setUse)}
      <div className="field">
        <label htmlFor={`${id}-n`}>What would make it better? (optional)</label>
        <textarea id={`${id}-n`} className="textarea" maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} data-testid="rate-note" />
      </div>
      <div>
        <button type="submit" className="btn btn-primary" disabled={!ready || a.busy} data-testid="rate-save">
          {a.busy ? "Working…" : "Store my rating"}
        </button>
      </div>
    </form>
  );
}

// ---- results -----------------------------------------------------------------------------------------------------------------------
function Results({ d, tenant }: { d: CalibrationView; tenant: string | null }) {
  if (!d.results.length) return null;
  const label = (type: string, key: string) => d.types.find((t) => t.content_type === type)?.rubric?.criteria.find((c) => c.key === key)?.label ?? key;
  return (
    <section className="card" data-testid="quality-results" aria-labelledby="quality-results-h">
      <div className="card-head">
        <h2 id="quality-results-h">What people said</h2>
      </div>
      <div className="card-body stack">
        {d.results.map((r) => (
          <article key={r.content_id} data-testid="quality-result" data-content-id={r.content_id} data-raters={r.raters}>
            <p style={{ margin: 0 }}>
              <Link href={contentHref(r.content_id, tenant)}>{r.title}</Link>{" "}
              <span className="small muted">
                {r.raters} {r.raters === 1 ? "person" : "people"}
                {r.practice ? " · practice run" : ""} · would post it: {r.use_it ?? "not reported"} · keeps its promise: {r.promise_kept ?? "not reported"}
              </span>
            </p>
            <p className="small" style={{ margin: "0.2rem 0" }}>
              {Object.entries(r.means).map(([k, v]) => `${label(r.content_type, k)} ${v ?? "not reported"}`).join(" · ")}
            </p>
            <p className="small muted" style={{ margin: 0 }} data-testid="quality-agreement">
              {r.agreement ? `The raters are at most one point apart in ${Math.round(r.agreement.within_one_point * 100)} % of the comparisons.` : "Only one person has rated it, so nothing can be said about agreement yet."}
            </p>
            {r.notes.map((n, i) => <p key={i} className="small" style={{ margin: 0 }}>“{n}”</p>)}
          </article>
        ))}
      </div>
    </section>
  );
}

// ---- rubric ------------------------------------------------------------------------------------------------------------------------
function Rubrics({ d, a, run }: { d: CalibrationView; a: Action; run: Run }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <section className="card" data-testid="quality-rubrics" aria-labelledby="quality-rubrics-h">
      <div className="card-head">
        <h2 id="quality-rubrics-h">What people look at</h2>
        <span className="small muted">One list for each kind of content.</span>
      </div>
      <div className="card-body stack">
        <RoleNote reason={d.why_not_manage} testId="quality-manage-why" />
        {!d.types.length ? <EmptyState title="No finished piece yet" testId="quality-rubrics-empty">The lists appear as soon as the brand has a finished piece.</EmptyState> : null}
        {d.types.map((t) => (
          <div key={t.content_type} data-testid="quality-rubric" data-type={t.content_type} data-adopted={!!t.rubric}>
            <div className="row" style={{ justifyContent: "space-between", gap: "0.5rem", flexWrap: "wrap" }}>
              <span>
                <strong className="small">{t.label}</strong>{" "}
                <span className="small muted">{t.rubric ? `Version ${t.rubric.version}, ${t.rubric.criteria.length} points, since ${formatUtc(t.rubric.created_at)}` : "Nobody has adopted a list yet. A proposal is ready."}</span>
              </span>
              {d.can_manage ? (
                <button type="button" className="btn btn-sm" onClick={() => setOpen(open === t.content_type ? null : t.content_type)} data-testid="rubric-open">
                  {t.rubric ? "Change" : "Look at the proposal"}
                </button>
              ) : null}
            </div>
            {open === t.content_type ? <RubricForm t={t} busy={a.busy} onSave={(criteria) => run(() => qualityApi.adopt({ brand_id: d.brand_id, content_type: t.content_type, criteria }), "Adopted. Ratings from now on use this list.", () => setOpen(null))} /> : null}
          </div>
        ))}
      </div>
    </section>
  );
}

function RubricForm({ t, busy, onSave }: { t: CalibrationType; busy: boolean; onSave: (c: Criterion[]) => void }) {
  const [rows, setRows] = useState<Criterion[]>(t.rubric?.criteria ?? t.proposal);
  const set = (i: number, k: keyof Criterion, v: string) => setRows(rows.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  const fields: [keyof Criterion, string][] = [["label", "Name"], ["question", "Question"], ["low", "1 means"], ["high", "5 means"]];
  const ready = rows.length >= 2 && rows.every((r) => r.label.trim().length >= 2 && r.question.trim().length >= 5);
  return (
    <form
      className="stack mt-2"
      data-testid="rubric-form"
      onSubmit={(e) => {
        e.preventDefault();
        onSave(rows);
      }}
    >
      {!t.rubric ? <Notice>This is a proposal. It applies only after you adopt it, changed or not.</Notice> : null}
      {rows.map((r, i) => (
        <div key={r.key} className="toolbar" data-testid="rubric-row" style={{ alignItems: "end" }}>
          {fields.map(([k, label]) => (
            <div key={k} className="field" style={{ flex: k === "question" ? "2 1 240px" : "1 1 130px" }}>
              <label htmlFor={`rubric-${t.content_type}-${i}-${k}`}>{label}</label>
              <input id={`rubric-${t.content_type}-${i}-${k}`} className="input" value={r[k]} maxLength={k === "label" ? 80 : k === "question" ? 300 : 200} onChange={(e) => set(i, k, e.target.value)} />
            </div>
          ))}
          <button type="button" className="btn btn-sm" disabled={rows.length <= 2} onClick={() => setRows(rows.filter((_, j) => j !== i))} aria-label={`Remove ${r.label}`}>
            Remove
          </button>
        </div>
      ))}
      <span className="btn-row">
        <button
          type="button"
          className="btn btn-sm"
          disabled={rows.length >= 12}
          onClick={() => {
            let n = rows.length + 1;
            while (rows.some((r) => r.key === `point_${n}`)) n += 1;
            setRows([...rows, { key: `point_${n}`, label: "", question: "", low: "", high: "" }]);
          }}
        >
          Add a point
        </button>
        <button type="submit" className="btn btn-primary btn-sm" disabled={!ready || busy} data-testid="rubric-save">
          Adopt this list
        </button>
      </span>
    </form>
  );
}

// ---- limits ------------------------------------------------------------------------------------------------------------------------
function Limits({ d, a, run }: { d: CalibrationView; a: Action; run: Run }) {
  const id = useId();
  const usable = d.types.filter((t) => t.rubric);
  const [f, setF] = useState<{ type: string; language: string; raters: string; reason: string; name: string; min: Record<string, string> }>({ type: "", language: "en", raters: "2", reason: "", name: "", min: {} });
  const t = usable.find((x) => x.content_type === f.type) ?? usable[0];
  const min = Object.fromEntries(Object.entries(f.min).filter(([k, v]) => v && t?.rubric?.criteria.some((c) => c.key === k)).map(([k, v]) => [k, Number(v)]));
  const signed = f.reason.trim().length >= 5 && f.name.trim().length >= 3;
  const label = (type: string, key: string) => d.types.find((x) => x.content_type === type)?.rubric?.criteria.find((c) => c.key === key)?.label ?? key;
  const lang = (k: string) => d.languages.find((l) => l.key === k)?.label ?? k;
  return (
    <section className="card" data-testid="quality-limits" aria-labelledby="quality-limits-h">
      <div className="card-head">
        <h2 id="quality-limits-h">Limits</h2>
        <span className="small muted">A piece below a limit cannot be approved for publication.</span>
      </div>
      <div className="card-body stack">
        {d.limits.length ? (
          <ul className="stack" style={{ listStyle: "none", margin: 0, padding: 0, gap: "0.5rem" }}>
            {d.limits.map((l) => (
              <li key={`${l.content_type}-${l.language}`} className="small" data-testid="quality-limit">
                <strong>
                  {d.types.find((x) => x.content_type === l.content_type)?.label ?? l.content_type}, {lang(l.language)}:
                </strong>{" "}
                {Object.entries(l.min_scores).map(([k, v]) => `${label(l.content_type, k)} at least ${v}`).join(", ")}, with {l.min_raters} rating{l.min_raters === 1 ? "" : "s"}. Set by {l.set_by_name} on {formatUtc(l.set_at)}: {l.reason}{" "}
                {d.can_manage ? (
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={!signed || a.busy}
                    title={signed ? undefined : "Write your name and the reason below first"}
                    data-testid="limit-lift"
                    onClick={() => run(() => qualityApi.limit({ brand_id: d.brand_id, content_type: l.content_type, platform: l.platform, language: l.language, min_scores: null, min_raters: null, reason: f.reason.trim(), name: f.name.trim() }), "The limit is lifted.")}
                  >
                    Lift it
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
        ) : (
          <p className="small" style={{ margin: 0 }} data-testid="quality-limits-empty">
            Nobody has set a limit, so ratings do not stop anything.
          </p>
        )}
        {d.can_manage && t ? (
          <form
            className="stack"
            data-testid="limit-form"
            onSubmit={(e) => {
              e.preventDefault();
              run(() => qualityApi.limit({ brand_id: d.brand_id, content_type: t.content_type, platform: t.platform, language: f.language, min_scores: min, min_raters: Number(f.raters), reason: f.reason.trim(), name: f.name.trim() }), "The limit applies from now on.");
            }}
          >
            <strong className="small">Set a limit</strong>
            <div className="toolbar">
              <div className="field">
                <label htmlFor={`${id}-t`}>Kind of content</label>
                <select id={`${id}-t`} className="select" value={t.content_type} onChange={(e) => setF({ ...f, type: e.target.value, min: {} })}>
                  {usable.map((x) => <option key={x.content_type} value={x.content_type}>{x.label}</option>)}
                </select>
              </div>
              <div className="field">
                <label htmlFor={`${id}-l`}>Language</label>
                <select id={`${id}-l`} className="select" value={f.language} onChange={(e) => setF({ ...f, language: e.target.value })}>
                  {d.languages.map((l) => <option key={l.key} value={l.key}>{l.label}</option>)}
                </select>
              </div>
              <div className="field">
                <label htmlFor={`${id}-r`}>How many people must rate</label>
                <input id={`${id}-r`} className="input" type="number" min={1} max={20} value={f.raters} onChange={(e) => setF({ ...f, raters: e.target.value })} data-testid="limit-raters" />
              </div>
            </div>
            <div className="toolbar">
              {t.rubric?.criteria.map((c) => (
                <div key={c.key} className="field" style={{ flex: "0 1 160px" }}>
                  <label htmlFor={`${id}-${c.key}`}>{c.label}: at least</label>
                  <input id={`${id}-${c.key}`} className="input" type="number" min={1} max={5} step={0.1} placeholder="no limit" value={f.min[c.key] ?? ""} onChange={(e) => setF({ ...f, min: { ...f.min, [c.key]: e.target.value } })} data-testid={`limit-${c.key}`} />
                </div>
              ))}
            </div>
            <div className="field">
              <label htmlFor={`${id}-w`}>Reason</label>
              <input id={`${id}-w`} className="input" maxLength={500} value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} data-testid="limit-reason" />
            </div>
            <div className="field">
              <label htmlFor={`${id}-n`}>Your first and last name</label>
              <input id={`${id}-n`} className="input" maxLength={120} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} data-testid="limit-name" />
            </div>
            <div>
              <button type="submit" className="btn btn-primary" disabled={!signed || !Object.keys(min).length || !Number(f.raters) || a.busy} data-testid="limit-save">
                Set the limit
              </button>
            </div>
          </form>
        ) : null}
      </div>
    </section>
  );
}

// ---- examples -----------------------------------------------------------------------------------------------------------------------
/** Pieces often share a title: the kind and the day tell them apart. */
const pieceName = (p: CalibrationView["pieces"][number], d: CalibrationView) =>
  [p.title, d.types.find((t) => t.content_type === p.content_type)?.label, p.made_at ? new Date(p.made_at).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : null].filter(Boolean).join(" · ");

function Examples({ d, a, run }: { d: CalibrationView; a: Action; run: Run }) {
  const id = useId();
  const [f, setF] = useState<{ piece: string; label: "good" | "bad"; why: string }>({ piece: "", label: "good", why: "" });
  return (
    <section className="card" data-testid="quality-examples" aria-labelledby="quality-examples-h">
      <div className="card-head">
        <h2 id="quality-examples-h">Good and bad examples</h2>
        <span className="small muted">They help everybody to use the scale in the same way.</span>
      </div>
      <div className="card-body stack">
        {d.examples.length ? (
          <ul className="small" style={{ margin: 0, paddingLeft: "1rem" }}>
            {d.examples.map((e) => (
              <li key={e.example_id} data-testid="quality-example" data-label={e.label}>
                <strong>{e.label === "good" ? "Good" : "Not good"}:</strong> {e.title}. {e.why}
              </li>
            ))}
          </ul>
        ) : (
          <p className="small muted" style={{ margin: 0 }}>No example yet.</p>
        )}
        {d.can_rate && d.pieces.length ? (
          <form
            className="toolbar"
            style={{ alignItems: "end" }}
            data-testid="example-form"
            onSubmit={(e) => {
              e.preventDefault();
              run(() => qualityApi.example({ brand_id: d.brand_id, content_id: f.piece, label: f.label, why: f.why.trim() }), "Added.", () => setF({ piece: "", label: "good", why: "" }));
            }}
          >
            <div className="field">
              <label htmlFor={`${id}-p`}>Piece</label>
              <select id={`${id}-p`} className="select" value={f.piece} onChange={(e) => setF({ ...f, piece: e.target.value })} data-testid="example-piece">
                <option value="">Choose a piece</option>
                {d.pieces.map((p) => <option key={p.content_id} value={p.content_id}>{pieceName(p, d)}</option>)}
              </select>
            </div>
            <div className="field">
              <label htmlFor={`${id}-l`}>It is</label>
              <select id={`${id}-l`} className="select" value={f.label} onChange={(e) => setF({ ...f, label: e.target.value as "good" | "bad" })}>
                <option value="good">a good example</option>
                <option value="bad">a bad example</option>
              </select>
            </div>
            <div className="field" style={{ flex: "2 1 240px" }}>
              <label htmlFor={`${id}-w`}>Why</label>
              <input id={`${id}-w`} className="input" maxLength={1000} value={f.why} onChange={(e) => setF({ ...f, why: e.target.value })} data-testid="example-why" />
            </div>
            <button type="submit" className="btn" disabled={!f.piece || f.why.trim().length < 5 || a.busy} data-testid="example-save">Add</button>
          </form>
        ) : null}
      </div>
    </section>
  );
}
