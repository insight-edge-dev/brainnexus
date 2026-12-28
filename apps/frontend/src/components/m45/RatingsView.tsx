"use client";

/**
 * /creative/ratings (Mission 45, PROPOSED beyond RC4): people look at a finished piece and answer the same questions every
 * time, before anybody tells them what the quality check said. Below, their answers stand beside the machine's verdict.
 */
import { useCallback, useId, useState, type FormEvent } from "react";
import type { RatingGroup, RatingIn, RatingPiece } from "../../contracts/generated";
import { productionAssets } from "../../lib/creative-lab-client";
import { formatUtc, platformLabel } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { PROMISES, SCALE, formatName, ratingsApi, unanswered, type Answers, type RatingNext, type RatingSummary } from "../../lib/ratings-client";
import { useSandbox } from "../../lib/use-sandbox";
import { pickBrand } from "../../lib/use-workflow";
import { AssetMedia, LabHeader, OfflineLab, useBrands } from "../creative-lab/shared";
import { BrandSelect, errText, newKey } from "../forms/shared";
import { SectionGate } from "../m41/common";
import { DataTable, type Column } from "../ui/kit";
import { EmptyState, Notice } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";

const NONE = Promise.resolve(null);
const EMPTY: Answers = { given: {}, promise: "", publish: "" };

export function RatingsView({ mode }: { mode: ApiMode }) {
  const id = useId();
  const brands = useBrands(mode);
  const [chosen, setChosen] = useState("");
  const [stored, setStored] = useState(false);
  const brand = pickBrand(brands.state.data?.items, chosen);
  const loadNext = useCallback(() => (brand ? ratingsApi.next(brand) : NONE), [brand]);
  const loadSummary = useCallback(() => (brand ? ratingsApi.summary(brand) : NONE), [brand]);
  const next = useSandbox<RatingNext | null>(mode, loadNext);
  const summary = useSandbox<RatingSummary | null>(mode, loadSummary);
  const refresh = () => (next.refresh(), summary.refresh());
  const header = <LabHeader title="Rate pieces" current="/creative/ratings" subtitle="Look at a finished piece and say what you see. What the quality check thought stays hidden until you have answered." onRefresh={mode === "connected-sandbox" ? refresh : undefined} />;
  if (mode !== "connected-sandbox")
    return (
      <>
        {header}
        <OfflineLab what="Rating pieces" />
      </>
    );
  return (
    <ResourceGate resources={[brands]} header={header} loadingLabel="Loading the pieces…" rows={2}>
      {() => (
        <>
          {header}
          <div className="stack">
            <BrandSelect id={`${id}-brand`} brands={brands.state.data?.items ?? []} value={brand} onChange={(b) => (setChosen(b), setStored(false))} />
            {brand ? (
              <>
                {stored ? <Notice tone="ok">Your answers are stored.</Notice> : null}
                <SectionGate state={next.state} retry={next.retry} what="The next piece" testId="rating-state" rows={3}>
                  {(d) => (d ? <Next key={d.piece?.report_id ?? "none"} brand={brand} d={d} done={() => (setStored(true), refresh())} /> : null)}
                </SectionGate>
                <SectionGate state={summary.state} retry={summary.retry} what="The answers so far" testId="rating-summary-state" rows={2}>
                  {(d) => (d ? <Summary d={d} /> : null)}
                </SectionGate>
              </>
            ) : (
              <EmptyState title="No brand yet">An administrator adds the first brand; this page then works for it.</EmptyState>
            )}
          </div>
        </>
      )}
    </ResourceGate>
  );
}

function Next({ brand, d, done }: { brand: string; d: RatingNext; done: () => void }) {
  if (!d.piece) return <EmptyState title="Nothing left to rate">You have rated every finished piece of this brand.</EmptyState>;
  return (
    <section className="card card-pad stack" aria-labelledby="rate-h" data-testid="rating-piece">
      <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap" }}>
        <h2 id="rate-h">{d.piece.headline || formatName(d.piece.format_key)}</h2>
        <span className="small muted">
          {formatName(d.piece.format_key)} for {platformLabel(d.piece.platform)} · {d.left} left for you
        </span>
      </div>
      <div style={{ display: "grid", gap: "1.2rem", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 20rem), 1fr))", alignItems: "start" }}>
        <Piece key={d.piece.report_id} brand={brand} piece={d.piece} />
        {d.may_rate ? <Form brand={brand} piece={d.piece} questions={d.questions} done={done} /> : <Notice>Rating needs a role in the team of this client.</Notice>}
      </div>
    </section>
  );
}

/** One part at a time, whole; a piece with several pictures is leafed through. */
function Piece({ brand, piece }: { brand: string; piece: RatingPiece }) {
  const assets = productionAssets({ assets: piece.assets });
  const [at, setAt] = useState(0);
  if (!assets.length) return <Notice tone="warn">The files of this piece cannot be shown.</Notice>;
  const n = Math.min(at, assets.length - 1), a = assets[n];
  return (
    <div role="group" aria-label="The piece" className="stack" style={{ minWidth: 0 }}>
      <AssetMedia key={`${a.sha}-${a.unitId}`} brand={brand} asset={a} maxHeight={520} />
      {assets.length > 1 ? (
        <div className="row" style={{ justifyContent: "center" }}>
          <button type="button" className="btn btn-sm" disabled={n === 0} onClick={() => setAt(n - 1)} data-testid="rating-before">Before</button>
          <span role="status" data-testid="rating-part">{n + 1} of {assets.length}</span>
          <button type="button" className="btn btn-sm" disabled={n === assets.length - 1} onClick={() => setAt(n + 1)} data-testid="rating-next">Next</button>
        </div>
      ) : null}
    </div>
  );
}

function Form({ brand, piece, questions, done }: { brand: string; piece: RatingPiece; questions: Record<string, string>; done: () => void }) {
  const id = useId();
  const [a, setA] = useState<Answers>(EMPTY);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const why = unanswered(questions, a);
  async function send(e: FormEvent) {
    e.preventDefault();
    if (why || busy || !a.promise) return;
    setBusy(true);
    setError(null);
    try {
      await ratingsApi.add({ brand_id: brand, report_id: piece.report_id, answers: a.given, promise: a.promise, publish: a.publish === "yes", note: note.trim() }, newKey());
      done();
    } catch (x) {
      setError(errText(x));
      setBusy(false);
    }
  }
  return (
    <form className="stack" onSubmit={send} aria-label="Your answers" data-testid="rating-form">
      {Object.entries(questions).map(([q, words]) => (
        <Choice key={q} name={`${id}-${q}`} legend={words} options={SCALE.map((label, i) => ({ value: String(i + 1), label }))} value={String(a.given[q] ?? "")} set={(v) => setA((x) => ({ ...x, given: { ...x.given, [q]: Number(v) } }))} />
      ))}
      <Choice name={`${id}-promise`} legend="Does it give what its title and cover promise?" options={Object.entries(PROMISES).map(([value, label]) => ({ value, label }))} value={a.promise} set={(v) => setA((x) => ({ ...x, promise: v as RatingIn["promise"] }))} />
      <Choice name={`${id}-publish`} legend="Would you publish it like this?" options={[{ value: "yes", label: "Yes" }, { value: "no", label: "No" }]} value={a.publish} set={(v) => setA((x) => ({ ...x, publish: v as "yes" | "no" }))} />
      <div className="field">
        <label htmlFor={`${id}-note`}>What should be different (optional)</label>
        <textarea id={`${id}-note`} className="input" rows={3} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
      </div>
      <div className="row" style={{ flexWrap: "wrap" }}>
        <button type="submit" className="btn btn-primary" disabled={!!why || busy} data-testid="rating-send">
          {busy ? "Storing…" : "Store my answers"}
        </button>
        <span className="small muted">{why ?? "The first answers count and cannot be changed. They approve nothing."}</span>
      </div>
      {error ? <Notice tone="bad">Not stored: {error}</Notice> : null}
    </form>
  );
}

function Choice({ name, legend, options, value, set }: { name: string; legend: string; options: { value: string; label: string }[]; value: string; set: (v: string) => void }) {
  return (
    <fieldset style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
      <legend style={{ padding: 0, marginBottom: "0.35rem" }}>{legend}</legend>
      <div className="row" style={{ flexWrap: "wrap", gap: "0.3rem 1rem" }}>
        {options.map((o) => (
          <label key={o.value} className="row" style={{ gap: "0.35rem", minHeight: 32 }}>
            <input type="radio" name={name} value={o.value} checked={value === o.value} onChange={() => set(o.value)} /> {o.label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

const COLUMNS = (questions: Record<string, string>): Column<RatingGroup>[] => [
  { id: "piece", head: "Kind of piece", cell: (g) => `${formatName(g.format_key)}, ${platformLabel(g.platform)}, ${g.language}` },
  { id: "answers", head: "Answers", num: true, cell: (g) => g.answers },
  { id: "people", head: "Average of 5", num: true, cell: (g) => g.people.toFixed(1) },
  { id: "publish", head: "Would publish", num: true, cell: (g) => `${Math.round(g.would_publish * 100)} %` },
  { id: "passed", head: "Check passed, people would not publish", num: true, cell: (g) => g.machine_passed_people_refused },
  { id: "held", head: "Check held back, people would publish", num: true, wide: true, cell: (g) => g.machine_held_people_accepted },
  { id: "weakest", head: "Weakest answer", wide: true, cell: (g) => questions[g.weakest] ?? g.weakest },
  { id: "mark", head: "Proposed pass mark", num: true, cell: (g) => g.proposed_pass_mark ?? "not enough answers" },
];

function Summary({ d }: { d: RatingSummary }) {
  return (
    <section className="card card-pad stack" aria-labelledby="rate-sum-h" data-testid="rating-summary">
      <h2 id="rate-sum-h">People and the quality check</h2>
      <DataTable
        caption="Answers of people beside the quality check"
        columns={COLUMNS(d.questions)}
        rows={d.groups}
        rowKey={(g) => `${g.format_key}-${g.platform}-${g.language}`}
        none={<span className="muted">Nobody has rated a piece of this brand yet.</span>}
        testId="rating-groups"
      />
      <p className="small muted" style={{ margin: 0 }}>A pass mark is proposed after {d.enough} answers of both kinds, for and against publishing. A person decides whether the quality check takes it over.</p>
      {d.notes.length ? (
        <>
          <h3>What people would change</h3>
          <ul className="list stack">
            {d.notes.map((n) => (
              <li key={`${n.report_id}-${n.at}`}>
                <strong>{n.headline || "Untitled piece"}</strong> <span className="small muted">{n.publish ? "would publish" : "would not publish"}, {formatUtc(n.at)}</span>
                <div>{n.note}</div>
              </li>
            ))}
          </ul>
        </>
      ) : null}
    </section>
  );
}
