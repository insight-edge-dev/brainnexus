"use client";

/**
 * Mission 45 (T07): what Google measures about own sites and keywords. Two ways in: the file a person exported (works now) and a
 * request to Google (switched off; the page says what is missing and who can give it). A practice row is always marked.
 */
import { useCallback, useId, useState } from "react";
import type { SearchConnection, SearchFigureList, SearchSource, SearchView } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import { toBase64 } from "../../lib/m43-ops";
import type { ApiMode } from "../../lib/mode";
import { figureName, figureText, searchApi } from "../../lib/search-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ConnectedOnly, ReasonDialog, RoleNote, ScopeBar, useAction, useWorkspaceScope } from "../m37/common";
import { SectionGate } from "../m41/common";
import { NoBrandInScope } from "../m41ld/common";
import { EmptyState, PageHeader } from "../ui/primitives";

type Run = (fn: () => Promise<unknown>, done: string, after?: () => void) => void;
type Shared = { d: SearchView; tenant: string | null; mode: ApiMode; busy: boolean; run: Run };
const STATE = { registered: "Waits for a second person", confirmed: "Right confirmed", withdrawn: "Withdrawn" } as const;
const MAX_FILE = 5 * 1024 * 1024;

export function SearchFiguresView({ mode }: { mode: ApiMode }) {
  return (
    <>
      <PageHeader eyebrow="Results" title="Google figures" subtitle="What Google measures about your own sites and keywords. Upload an export today; asking Google directly stays off until it is allowed." />
      {mode === "connected-sandbox" ? <SearchFigures mode={mode} /> : <ConnectedOnly what="This page" />}
    </>
  );
}

function SearchFigures({ mode }: { mode: ApiMode }) {
  const scope = useWorkspaceScope(mode);
  const { settled, brandId, tenantParam } = scope;
  const load = useCallback(() => (settled && brandId ? searchApi.view(brandId, tenantParam) : new Promise<SearchView>(() => {})), [settled, brandId, tenantParam]);
  const s = useSandbox<SearchView>(mode, load);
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
    <div className="stack" data-testid="search-figures">
      <ScopeBar scope={scope} />
      <ActionStatus a={a} testId="search-action" />
      {settled && !brandId ? <NoBrandInScope scope={scope} testId="search-no-brand" /> : (
        <SectionGate state={s.state} retry={s.retry} what="Google figures" testId="search-state">
          {(d) => (
            <>
              <RoleNote reason={d.why_not} testId="search-why" />
              {d.sources.map((x) => (
                <SourceCard key={`${d.brand_id}-${x.key}`} x={x} d={d} tenant={tenantParam} mode={mode} busy={a.busy} run={run} />
              ))}
            </>
          )}
        </SectionGate>
      )}
    </div>
  );
}

function SourceCard({ x, ...s }: Shared & { x: SearchSource }) {
  const [adding, setAdding] = useState(false);
  const missing = x.needs.filter((n) => !n.ok);
  return (
    <section className="card" data-testid="search-source" data-source={x.key} aria-labelledby={`src-${x.key}`}>
      <div className="card-head">
        <h2 id={`src-${x.key}`}>{x.label}</h2>
        <span className={`badge ${missing.length ? "" : "badge-ok"}`} data-testid="search-direct">{missing.length ? "Asking Google: off" : "Asking Google: possible"}</span>
      </div>
      <div className="card-body stack">
        <p className="small" style={{ margin: 0 }}>{x.what} {x.note ? <span className="muted">{x.note}</span> : null}</p>
        <details>
          <summary className="small">{missing.length ? `What is missing to ask Google directly (${missing.length})` : "What the direct way uses"}</summary>
          <ul className="small" data-testid="search-needs">
            {x.needs.map((n) => (
              <li key={n.what} data-ok={n.ok}>
                <strong>{n.ok ? "There:" : "Missing:"}</strong> {n.what} <span className="muted">Who can change it: {n.who}.</span>
              </li>
            ))}
          </ul>
        </details>
        {x.connections.length ? x.connections.map((c) => <Connection key={c.connection_id} x={x} c={c} {...s} />) : <p className="small muted" style={{ margin: 0 }} data-testid="search-none">Nothing is registered here yet.</p>}
        {s.d.can_change ? (
          adding ? (
            <RegisterForm x={x} d={s.d} busy={s.busy} run={s.run} onClose={() => setAdding(false)} />
          ) : (
            <div>
              <button type="button" className="btn btn-sm" onClick={() => setAdding(true)} data-testid="search-add">
                {x.subject === "site" ? "Add a site" : x.subject === "account" ? "Add an account" : "Add a country"}
              </button>
            </div>
          )
        ) : null}
      </div>
    </section>
  );
}

function RegisterForm({ x, d, busy, run, onClose }: Pick<Shared, "d" | "busy" | "run"> & { x: SearchSource; onClose: () => void }) {
  const id = useId();
  const [f, setF] = useState({ subject: x.subject === "country" ? (d.countries[0]?.key ?? "") : "", note: "", until: "", daily: String(x.default_daily), hours: String(x.default_fresh_hours), own: false });
  const right = x.rights[0];
  const ready = f.subject.trim().length >= 2 && f.note.trim().length >= 5 && f.own && Number(f.daily) >= 1 && Number(f.hours) >= 1;
  return (
    <form
      className="stack"
      data-testid="search-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (ready && right)
          run(
            () => searchApi.register({ brand_id: d.brand_id, source: x.key, subject: f.subject.trim(), rights: right.key, rights_note: f.note.trim(), expires_on: f.until || null, daily_quota: Number(f.daily), fresh_for_hours: Number(f.hours) }),
            "Registered. You can upload a file now; another person confirms the right for direct requests.",
            onClose,
          );
      }}
    >
      <div className="toolbar" style={{ alignItems: "end" }}>
        <div className="field" style={{ flex: "2 1 240px" }}>
          <label htmlFor={`${id}-s`}>{x.subject === "site" ? "Address of the site" : x.subject === "account" ? "Number of the Google Ads account" : "Country"}</label>
          {x.subject === "country" ? (
            <select id={`${id}-s`} className="select" value={f.subject} onChange={(e) => setF({ ...f, subject: e.target.value })} data-testid="search-subject">
              {d.countries.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
            </select>
          ) : (
            <input id={`${id}-s`} className="input" value={f.subject} maxLength={300} placeholder={x.subject === "site" ? "https://www.example.com/" : "123-456-7890"} onChange={(e) => setF({ ...f, subject: e.target.value })} data-testid="search-subject" />
          )}
        </div>
        <div className="field">
          <label htmlFor={`${id}-u`}>The right ends on (optional)</label>
          <input id={`${id}-u`} type="date" className="input" value={f.until} onChange={(e) => setF({ ...f, until: e.target.value })} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-q`}>Requests a day at most</label>
          <input id={`${id}-q`} type="number" min={1} max={10000} className="input" value={f.daily} onChange={(e) => setF({ ...f, daily: e.target.value })} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-h`}>Up to date for (hours)</label>
          <input id={`${id}-h`} type="number" min={1} max={8760} className="input" value={f.hours} onChange={(e) => setF({ ...f, hours: e.target.value })} />
        </div>
      </div>
      <div className="field">
        <label htmlFor={`${id}-n`}>Where does the right come from?</label>
        <input id={`${id}-n`} className="input" value={f.note} maxLength={500} placeholder="For example: the client owns the domain, contract of March" onChange={(e) => setF({ ...f, note: e.target.value })} data-testid="search-note" />
      </div>
      <label className="row small" style={{ gap: "0.4rem" }}>
        <input type="checkbox" checked={f.own} onChange={(e) => setF({ ...f, own: e.target.checked })} data-testid="search-own" /> {right?.label}
      </label>
      <span className="btn-row">
        <button type="submit" className="btn btn-primary btn-sm" disabled={!ready || busy} data-testid="search-save">Register</button>
        <button type="button" className="btn btn-sm" onClick={onClose}>Close</button>
      </span>
    </form>
  );
}

function Connection({ x, c, d, tenant, mode, busy, run }: Shared & { x: SearchSource; c: SearchConnection }) {
  const [ask, setAsk] = useState<"confirm" | "withdraw" | null>(null);
  const [show, setShow] = useState(false);
  const missing = x.needs.some((n) => !n.ok);
  const place = x.subject === "country" ? (d.countries.find((k) => k.key === c.site)?.label ?? c.site) : c.site;
  return (
    <article className="stack mt-2" style={{ gap: "0.5rem" }} data-testid="search-connection" data-state={c.state} data-rows={c.rows}>
      <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem" }}>
        <strong style={{ overflowWrap: "anywhere" }}>{place}</strong>
        <span className={`badge ${c.ended ? "badge-bad" : c.state === "confirmed" ? "badge-ok" : "badge-warn"}`} data-testid="search-right">{c.ended ? "The right has ended" : STATE[c.state]}</span>
      </div>
      <p className="small muted" style={{ margin: 0 }} data-testid="search-health">
        {c.health} {c.rows ? `${c.rows} rows, the newest of ${c.newest_day}.` : ""} {c.cursor_day ? `Read up to ${c.cursor_day}.` : ""} {c.used_today} of {c.daily_quota} requests used today.
        {c.not_before ? ` Next try from ${formatUtc(c.not_before)}.` : ""}
      </p>
      <p className="small muted" style={{ margin: 0 }}>Right: {c.rights_note}{c.expires_on ? `, until ${c.expires_on}` : ""}.</p>
      {d.can_change ? <FileForm x={x} c={c} busy={busy} run={run} /> : null}
      <span className="btn-row">
        {c.rows ? (
          <button type="button" className="btn btn-sm" aria-expanded={show} onClick={() => setShow(!show)} data-testid="search-show">{show ? "Hide the figures" : "Show the figures"}</button>
        ) : null}
        {c.state === "registered" ? (
          <button type="button" className="btn btn-sm" disabled={!!c.confirm_blocked || busy} title={c.confirm_blocked ?? undefined} onClick={() => setAsk("confirm")} data-testid="search-confirm">Confirm the right</button>
        ) : null}
        {d.can_change ? <button type="button" className="btn btn-sm" disabled={busy} onClick={() => setAsk("withdraw")} data-testid="search-withdraw">Withdraw</button> : null}
      </span>
      {c.state === "registered" && c.confirm_blocked ? <p className="small muted" style={{ margin: 0 }} data-testid="search-confirm-why">{c.confirm_blocked}</p> : null}
      {d.can_change && !missing && c.state === "confirmed" && !c.ended ? <AskForm x={x} c={c} d={d} busy={busy} run={run} /> : null}
      {show ? <Figures key={`${c.rows}-${c.runs[0]?.run_id ?? ""}`} id={c.connection_id} tenant={tenant} mode={mode} /> : null}
      {c.runs.length ? <Runs c={c} can={d.can_change} busy={busy} run={run} /> : null}
      {ask ? (
        <ReasonDialog
          title={ask === "confirm" ? "Confirm the right" : "Withdraw and remove the figures"}
          minLength={5}
          busy={busy}
          confirmLabel={ask === "confirm" ? "Confirm" : "Withdraw"}
          onCancel={() => setAsk(null)}
          onConfirm={(note: string) => run(() => searchApi.decide(c.connection_id, ask === "confirm", note), ask === "confirm" ? "The right is confirmed." : "Withdrawn. The figures are removed.", () => setAsk(null))}
        >
          {ask === "confirm" ? <p>You say that this client may read these figures: {c.rights_note}.</p> : <p>All figures of {place} are removed. The list of what was done stays.</p>}
        </ReasonDialog>
      ) : null}
    </article>
  );
}

function FileForm({ x, c, busy, run }: Pick<Shared, "busy" | "run"> & { x: SearchSource; c: SearchConnection }) {
  const id = useId();
  const [file, setFile] = useState<File | null>(null);
  const [day, setDay] = useState("");
  const big = !!file && file.size > MAX_FILE;
  return (
    <details data-testid="search-file">
      <summary className="small">Upload an export</summary>
      <p className="small muted">{x.export}</p>
      <div className="toolbar" style={{ alignItems: "end" }}>
        <div className="field">
          <label htmlFor={`${id}-f`}>File</label>
          <input id={`${id}-f`} type="file" className="input" accept=".csv,.zip,.json" onChange={(e) => setFile(e.target.files?.[0] ?? null)} data-testid="search-file-input" />
        </div>
        <div className="field">
          <label htmlFor={`${id}-d`}>Exported on</label>
          <input id={`${id}-d`} type="date" className="input" value={day} onChange={(e) => setDay(e.target.value)} data-testid="search-file-day" />
        </div>
        <button
          type="button"
          className="btn btn-primary btn-sm"
          disabled={!file || !day || big || busy || c.ended}
          data-testid="search-file-save"
          onClick={() => file && run(async () => searchApi.upload(c.connection_id, { filename: file.name, exported_on: day, content_base64: toBase64(new Uint8Array(await file.arrayBuffer())) }), "The file is read. Its figures are stored.")}
        >
          Read the file
        </button>
      </div>
      {big ? <p className="small field-error">The file is larger than 5 MB.</p> : null}
    </details>
  );
}

function AskForm({ x, c, d, busy, run }: Pick<Shared, "d" | "busy" | "run"> & { x: SearchSource; c: SearchConnection }) {
  const id = useId();
  const [list, setList] = useState("");
  const [country, setCountry] = useState(d.countries[0]?.key ?? "IN");
  const lines = list.split("\n").map((v) => v.trim()).filter(Boolean).slice(0, 50);
  return (
    <div className="toolbar" style={{ alignItems: "end" }}>
      {x.unit === "day" ? null : (
        <div className="field" style={{ flex: "2 1 260px" }}>
          <label htmlFor={`${id}-l`}>{x.unit === "terms" ? "Keywords, one in each line" : "Pages, one in each line (empty: the start page)"}</label>
          <textarea id={`${id}-l`} className="textarea" value={list} onChange={(e) => setList(e.target.value)} />
        </div>
      )}
      {x.unit === "terms" ? (
        <div className="field">
          <label htmlFor={`${id}-c`}>Country</label>
          <select id={`${id}-c`} className="select" value={country} onChange={(e) => setCountry(e.target.value)}>
            {d.countries.map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}
          </select>
        </div>
      ) : null}
      <button type="button" className="btn btn-sm" disabled={busy} data-testid="search-ask" onClick={() => run(() => searchApi.ask(c.connection_id, { pages: x.unit === "page" ? lines : [], terms: x.unit === "terms" ? lines : [], country, language: "en" }), "Asked. The result is in the list below.")}>
        Ask Google now
      </button>
    </div>
  );
}

function Figures({ id, tenant, mode }: { id: string; tenant: string | null; mode: ApiMode }) {
  const load = useCallback(() => searchApi.figures(id, tenant), [id, tenant]);
  const s = useSandbox<SearchFigureList>(mode, load);
  return (
    <SectionGate state={s.state} retry={s.retry} what="Figures" testId="search-rows-state">
      {(f) => {
        if (!f.rows.length) return <EmptyState title="No figures">Nothing is stored here.</EmptyState>;
        const names = [...new Set(f.rows.flatMap((r) => Object.keys(r.figures)))].slice(0, 8);
        return (
          <div className="table-wrap" tabIndex={0} role="region" aria-label="Figures">
            <table className="table" data-testid="search-rows">
              <thead>
                <tr>
                  <th scope="col">Day</th>
                  <th scope="col">What</th>
                  {names.map((n) => <th key={n} scope="col">{figureName(n)}</th>)}
                </tr>
              </thead>
              <tbody>
                {f.rows.map((r, i) => (
                  <tr key={i} data-testid="search-row">
                    <td>{r.observed_on}</td>
                    <td style={{ overflowWrap: "anywhere" }}>
                      {Object.values(r.subject).map(figureText).join(" · ")} {r.practice ? <span className="badge badge-warn">Practice data</span> : null}
                    </td>
                    {names.map((n) => <td key={n}>{figureText(r.figures[n])}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
            {f.rows.length === 200 ? <p className="small muted">The 200 most useful rows are shown.</p> : null}
          </div>
        );
      }}
    </SectionGate>
  );
}

function Runs({ c, can, busy, run }: { c: SearchConnection; can: boolean; busy: boolean; run: Run }) {
  return (
    <details>
      <summary className="small">What was read ({c.runs.length})</summary>
      <ul className="small" data-testid="search-runs">
        {c.runs.map((r) => (
          <li key={r.run_id} data-outcome={r.outcome}>
            {formatUtc(r.created_at)}: {r.kind === "upload" ? `file ${r.source_name}, exported on ${r.exported_on}. ` : "request to Google. "}
            {r.message} {r.synthetic ? <span className="badge badge-warn">Practice data</span> : null}{" "}
            {r.deleted_at ? (
              <span className="muted">Removed on {formatUtc(r.deleted_at)}.</span>
            ) : r.kind === "upload" && can ? (
              <button type="button" className="btn btn-sm" disabled={busy} onClick={() => run(() => searchApi.removeFile(c.connection_id, r.run_id), "The file and its figures are removed.")} data-testid="search-file-remove">Remove this file</button>
            ) : null}
          </li>
        ))}
      </ul>
    </details>
  );
}
