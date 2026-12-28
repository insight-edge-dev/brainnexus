"use client";

/** Figures and observed demand entered the way a person has them (Mission 45): a pasted export, a sentence, a day. */
import { useId, useRef, useState, type ReactNode } from "react";
import type { ResearchBackfillCreate, ResearchRunResult, ResearchSignalsCreate } from "../../contracts/generated";
import { FormErrors, errText, newKey, useActorRoles } from "../forms/shared";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { researchApi } from "../../lib/research-client";
import {
  ABOUT, AI_MAY, LEVEL_NAMES, MAX_LINES, NO_FIGURES, NO_SIGNAL, SEEN_AS, SPANS, UNITS, figuresBody, figuresErrors, parseFigures, signalBody, signalErrors,
  type FiguresForm, type SignalForm, type Span,
} from "../../lib/research-entry";
import { ROLE_REQUIREMENTS, roleBlock } from "../../lib/roles";
import { DataTable } from "../ui/kit";
import { Notice } from "../ui/primitives";
import { Segments } from "../ui/surface";
import { ApprovalLink } from "../ui/workflow";

const HELD: Record<string, string> = {
  SOURCE_NOT_AUTHORIZED: "The source was not accepted, so nothing counts.",
  CONFLICTING_EVIDENCE: "The two places say different things, so this waits until somebody clears it up.",
  PENDING_EVIDENCE: "Only one place says so. Enter it again together with a second, different place that confirms it.",
  NO_CANDIDATE_SIGNAL: "Nothing could be used: the observation is too old or incomplete.",
  TRADE_CALL_REFUSED: "It reads like a call to buy or sell. That is never used. This check is strict on purpose and sometimes refuses an ordinary sentence: then say it without the words for buying, selling and prices. Write what people ask about instead.",
};

/** The same entry is sent under the same key again after a lost connection, so it is never stored twice. */
function useEntry<B>(send: (body: B, key: string) => Promise<ResearchRunResult>, onDone: () => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ResearchRunResult | null>(null);
  const kept = useRef<{ body: B; key: string } | null>(null);
  const changed = () => {
    kept.current = null;
    setError(null);
    setResult(null);
  };
  async function submit(make: () => B): Promise<boolean> {
    kept.current ??= { body: make(), key: newKey() };
    setBusy(true);
    setError(null);
    try {
      setResult(await send(kept.current.body, kept.current.key));
      kept.current = null;
      onDone();
      return true;
    } catch (e) {
      setError(errText(e));
      return false;
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, result, changed, submit };
}

function Field({ label, hint, value, onChange, type = "text", max = 200, testId }: { label: string; hint?: string; value: string; onChange: (v: string) => void; type?: "text" | "date"; max?: number; testId: string }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input id={id} type={type} className="input" maxLength={type === "text" ? max : undefined} value={value} onChange={(e) => onChange(e.target.value)} aria-describedby={hint ? `${id}-h` : undefined} data-testid={testId} />
      {hint ? <span id={`${id}-h`} className="small muted">{hint}</span> : null}
    </div>
  );
}

function Choose({ label, value, options, onChange, testId }: { label: string; value: string; options: { value: string; label: string }[]; onChange: (v: string) => void; testId: string }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select id={id} className="select" value={value} onChange={(e) => onChange(e.target.value)} data-testid={testId}>
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
    </div>
  );
}

function Stored({ result, testId, what }: { result: ResearchRunResult; testId: string; what: string }) {
  const waits = !!result.approval_id;
  return (
    <div role="status" className="stack" data-testid={testId} data-status={result.status}>
      <Notice tone={waits ? "ok" : "warn"}>
        {waits ? "Stored. It counts after a second person approved it." : `Stored, but it does not count. ${HELD[result.failure_code ?? ""] ?? result.failure_message ?? "The reason is in the list below."}`}
      </Notice>
      {waits ? <ApprovalLink approvalId={result.approval_id} decision={result.approval_decision} what={what} /> : null}
    </div>
  );
}

function Send({ blocked, busy, ready, label, onClick, testId }: { blocked: string | null; busy: boolean; ready: boolean; label: string; onClick: () => void; testId: string }) {
  return (
    <div className="stack">
      {blocked ? <Notice tone="warn"><span data-testid={`${testId}-blocked`}>{blocked}</span></Notice> : null}
      <div className="btn-row">
        <button type="button" className="btn btn-primary" disabled={!!blocked || busy || !ready} onClick={onClick} data-testid={testId}>{busy ? "Storing…" : label}</button>
      </div>
    </div>
  );
}

function EnterFigures({ brand, blocked, now, onDone }: { brand: string; blocked: string | null; now: number; onDone: () => void }) {
  const id = useId();
  const [f, setF] = useState<FiguresForm>(NO_FIGURES);
  const [fileError, setFileError] = useState<string | null>(null);
  const s = useEntry<ResearchBackfillCreate>(researchApi.submitBackfill, onDone);
  const set = (p: Partial<FiguresForm>) => {
    s.changed();
    setF((x) => ({ ...x, ...p }));
  };
  const parsed = parseFigures(f.lines, f.span, now);
  const errors = figuresErrors(f, now);
  const begun = Object.keys(f).some((k) => f[k as keyof FiguresForm] !== NO_FIGURES[k as keyof FiguresForm]);
  async function read(file: File | undefined) {
    setFileError(null);
    if (!file) return;
    if (file.size > 200_000) return setFileError(`This file is too large. At most ${MAX_LINES} lines are read at once.`);
    set({ lines: await file.text(), proof: f.proof || file.name.slice(0, 200) });
  }
  return (
    <div className="stack" data-testid="enter-figures">
      <div className="form-grid">
        <Field label="What was measured" hint="For example: Bookings" value={f.measure} onChange={(measure) => set({ measure })} max={48} testId="figures-measure" />
        <Field label="Where the figures come from" hint="For example: Shop till" value={f.source} onChange={(source) => set({ source })} max={80} testId="figures-source" />
        <Field label="Where it can be looked up" hint="The file, report or link" value={f.proof} onChange={(proof) => set({ proof })} testId="figures-proof" />
        <Field label="Place, if only one is meant" hint="For example: Pune. Empty means everywhere" value={f.region} onChange={(region) => set({ region })} max={60} testId="figures-region" />
        <Choose label="It shows" value={f.about} onChange={(about) => set({ about })} options={ABOUT} testId="figures-about" />
        <Choose label="Written as" value={f.unit} onChange={(unit) => set({ unit })} options={UNITS} testId="figures-unit" />
        <Choose label="May AI read them?" value={f.ai} onChange={(ai) => set({ ai })} options={AI_MAY} testId="figures-ai" />
      </div>
      <div className="stack" style={{ gap: 6 }}>
        <span className="small">Each line covers, from its date on</span>
        <Segments<Span> label="Each line covers" value={f.span} options={[...SPANS]} onChange={(span) => set({ span })} testId="figures-span" />
      </div>
      <div className="field">
        <label htmlFor={`${id}-lines`}>Figures, one line each</label>
        <textarea id={`${id}-lines`} className="textarea" rows={6} value={f.lines} onChange={(e) => set({ lines: e.target.value })} placeholder={"2026-11-02, 118\n2026-11-09, 131"} aria-describedby={`${id}-lines-h`} data-testid="figures-lines" />
        <span id={`${id}-lines-h`} className="small muted">The date, then the figure. A whole month is written as 2026-11. A line without a figure stays missing and is never counted as 0.</span>
      </div>
      <div className="field">
        <label htmlFor={`${id}-file`}>Or take them from a CSV file</label>
        <input id={`${id}-file`} type="file" accept=".csv,.txt,text/csv,text/plain" className="input" onChange={(e) => void read(e.target.files?.[0])} data-testid="figures-file" />
        {fileError ? <Notice tone="bad">{fileError}</Notice> : null}
      </div>
      {parsed.figures.length ? (
        <details data-testid="figures-read-list">
          <summary>{`${parsed.figures.length} read${parsed.heading ? ", heading left out" : ""}${parsed.figures.some((x) => x.value === null) ? `, ${parsed.figures.filter((x) => x.value === null).length} without a figure` : ""}`}</summary>
          <DataTable
            caption="What was read"
            rows={parsed.figures}
            rowKey={(x) => `${x.start}|${x.end}`}
            none={null}
            testId="figures-read"
            columns={[
              { id: "a", head: "From", cell: (x) => x.start.slice(0, 10) },
              { id: "b", head: "Until before", cell: (x) => x.end.slice(0, 10) },
              { id: "v", head: "Figure", cell: (x) => (x.value === null ? "Missing" : x.value.toLocaleString("en")) },
            ]}
          />
        </details>
      ) : null}
      {begun && !s.result ? <FormErrors errors={errors} testId="figures-errors" /> : null}
      <Send blocked={blocked} busy={s.busy} ready={!errors.length && !s.result} label="Store these figures" onClick={() => void s.submit(() => figuresBody(brand, f, now, newKey().slice(0, 8)))} testId="figures-send" />
      {s.error ? <Notice tone="bad">{s.error}</Notice> : null}
      {s.result ? <Stored result={s.result} testId="figures-stored" what="whether these figures count for the brand" /> : null}
    </div>
  );
}

function ReportDemand({ brand, blocked, now, onDone }: { brand: string; blocked: string | null; now: number; onDone: () => void }) {
  const [f, setF] = useState<SignalForm>(NO_SIGNAL);
  const s = useEntry<ResearchSignalsCreate>(researchApi.submitSignals, onDone);
  const set = (p: Partial<SignalForm>) => {
    s.changed();
    setF((x) => ({ ...x, ...p }));
  };
  const errors = signalErrors(f, now);
  const begun = Object.keys(f).some((k) => f[k as keyof SignalForm] !== NO_SIGNAL[k as keyof SignalForm]);
  const alone = !errors.length && !f.second.trim();
  return (
    <div className="stack" data-testid="report-demand">
      <div className="form-grid">
        <Field label="Subject" hint="For example: Rye starter" value={f.subject} onChange={(subject) => set({ subject })} max={160} testId="demand-subject" />
        <Field label="What was seen" hint="One sentence" value={f.seen} onChange={(seen) => set({ seen })} max={300} testId="demand-seen" />
        <Choose label="What it is" value={f.as} onChange={(as) => set({ as })} options={SEEN_AS} testId="demand-as" />
        <Field label="Seen on" type="date" value={f.on} onChange={(on) => set({ on })} testId="demand-on" />
        <Field label="First place it was seen" hint="For example: Class bookings" value={f.first} onChange={(first) => set({ first })} max={80} testId="demand-first" />
        <Field label="First place: where to look it up" hint="The file, report or link" value={f.firstProof} onChange={(firstProof) => set({ firstProof })} testId="demand-first-proof" />
        <Field label="Second place that confirms it" value={f.second} onChange={(second) => set({ second })} max={80} testId="demand-second" />
        <Field label="Second place: where to look it up" value={f.secondProof} onChange={(secondProof) => set({ secondProof })} testId="demand-second-proof" />
        <Choose label="Risk for the brand" value={f.risk} onChange={(risk) => set({ risk })} options={LEVEL_NAMES} testId="demand-risk" />
        <Choose label="Urgency" value={f.urgency} onChange={(urgency) => set({ urgency })} options={LEVEL_NAMES} testId="demand-urgency" />
        <Choose label="May AI read it?" value={f.ai} onChange={(ai) => set({ ai })} options={AI_MAY} testId="demand-ai" />
      </div>
      <div className="stack" style={{ gap: 6 }}>
        <span className="small">It counts, from that day on, for</span>
        <Segments<Span> label="It counts for" value={f.span} options={[...SPANS]} onChange={(span) => set({ span })} testId="demand-span" />
      </div>
      {begun && !s.result ? <FormErrors errors={errors} testId="demand-errors" /> : null}
      {alone && !s.result ? <Notice tone="info"><span data-testid="demand-alone">With one place only this is stored but does not count. Name a second, different place if there is one.</span></Notice> : null}
      <Send blocked={blocked} busy={s.busy} ready={!errors.length && !s.result} label="Store this observation" onClick={() => void s.submit(() => signalBody(brand, f, newKey().slice(0, 8)))} testId="demand-send" />
      {s.error ? <Notice tone="bad">{s.error}</Notice> : null}
      {s.result ? <Stored result={s.result} testId="demand-stored" what="whether this subject may steer the next pieces" /> : null}
    </div>
  );
}

type Tab = "figures" | "demand";

export function ResearchEntry({ mode, brand, onDone }: { mode: ApiMode; brand: string; onDone: () => void }) {
  const [now] = useState(() => Date.now());
  const [tab, setTab] = useState<Tab>("figures");
  const blocked = roleBlock(useActorRoles(mode), ROLE_REQUIREMENTS.researchEditor);
  const text: Record<Tab, ReactNode> = {
    figures: "Figures from your own reports. They count in the next calculation of this brand after a second person approved them.",
    demand: "A subject people want to know about. Confirmed by two places and approved by a second person, it moves up when the next subject is chosen.",
  };
  return (
    <section className="card card-pad stack" data-testid="research-entry" aria-label="Enter figures or observed demand" data-as-of={formatUtc(new Date(now).toISOString())}>
      <h2 id="research-entry-h" style={{ margin: 0 }}>Enter what you know</h2>
      <Segments<Tab> label="What to enter" value={tab} options={[{ id: "figures", label: "Figures" }, { id: "demand", label: "Observed demand" }]} onChange={setTab} testId="entry-tab" />
      <p className="small muted" style={{ margin: 0 }}>{text[tab]}</p>
      {/* both stay mounted, so changing the tab loses nothing that was typed */}
      <div hidden={tab !== "figures"}><EnterFigures brand={brand} blocked={blocked} now={now} onDone={onDone} /></div>
      <div hidden={tab !== "demand"}><ReportDemand brand={brand} blocked={blocked} now={now} onDone={onDone} /></div>
    </section>
  );
}
