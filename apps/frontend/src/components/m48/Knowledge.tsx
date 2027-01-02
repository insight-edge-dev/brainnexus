"use client";

/** Documents and Knowledge Library, Knowledge Review Queue, Facts and Claims, Ask Company Knowledge (Mission 48, PROPOSED ADR-0089). A person decides about the statements they ticked; there is no way to decide about all. */
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useCallback, useState } from "react";
import type { CiAnswer, CiAnswers, CiContradictions, CiDecisions, CiFact, CiFactIn, CiFacts, CiGaps, CiModel, CiPage, CiPageOne, CiPages } from "../../contracts/generated";
import { CATEGORY, FLAG, KIND, MOST_CHOSEN, PAGE, categoryText, decidedText, factState, happened, kindText, notDecided, pageState, pathOf, plural, published, sentence, whyText } from "../../lib/company-client";
import { formatUtc } from "../../lib/format";
import { microcredits } from "../../lib/multiclient-client";
import { dateText } from "../../lib/studio-client";
import { useSandbox } from "../../lib/use-sandbox";
import { Pager, ReasonDialog } from "../m37/common";
import { SectionGate } from "../m41/common";
import { CreditsInput } from "../m44/CreditsInput";
import { Choice, Labelled, Text } from "../m47/parts";
import { SyntheticLabel } from "../SyntheticLabel";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Drawer, FilterRow, FilterSelect, StateTag } from "../ui/kit";
import { EmptyState, Notice } from "../ui/primitives";
import { Segments } from "../ui/surface";
import { Away, Facts, LooksOnly, Muted, Next, Outcome, Pick, SearchBox, Section, Statement, at, useDo, type Ctx } from "./parts";

const options = (all: string, o: Record<string, string>) => [{ value: "", label: all }, ...Object.entries(o).map(([value, label]) => ({ value, label }))];

/** The filters of one list; every change begins again at the first page of it. */
function useFilters<T extends Record<string, string>>(start: T) {
  const [f, setF] = useState(start);
  const [offset, setOffset] = useState(0);
  return { f, offset, setOffset, set: (k: keyof T) => (v: string) => { setF((x) => ({ ...x, [k]: v })); setOffset(0); }, clear: () => { setF(Object.fromEntries(Object.keys(start).map((k) => [k, ""])) as T); setOffset(0); }, any: Object.values(f).some(Boolean) };
}

// ---- pages --------------------------------------------------------------------------------------------------------------------------------
export function Library({ c }: { c: Ctx }) {
  const q = useSearchParams();
  const { f, set, offset, setOffset, clear, any } = useFilters({ state: q.get("state") ?? "", source: q.get("source") ?? "", q: "", from: "", to: "", undated: "" });
  const { state, source, q: words, from, to, undated } = f;
  const s = useSandbox<CiPages>(c.mode, useCallback(() => c.api.pages({ state, source_id: source, q: words, date_from: from, date_to: to, undated: undated ? true : null, offset }), [c.api, state, source, words, from, to, undated, offset]));
  const a = useDo(s.refresh, c.refresh);
  const [chosen, setChosen] = useState<string[]>([]);
  const [open, setOpen] = useState<string | null>(null);
  const [asks, setAsks] = useState(false);
  const counts = s.state.data?.counts ?? {};
  return (
    <Section title="Pages" testId="library" note="A page counts for the day it was published. When it names none, that is said." right={<Next c={c} href="/intelligence/library">Documents you uploaded</Next>}>
      <FilterRow count={s.state.data ? plural(s.state.data.total, "page", "pages") : undefined} onReset={any ? clear : undefined}>
        <SearchBox key={words ? "s" : "e"} label="Search titles and addresses" value={words} onSearch={set("q")} />
        <FilterSelect label="State" value={state} onChange={set("state")} testId="library-state" options={[{ value: "", label: "Every state" }, ...["read", "found", "failed", "outside", "skipped", "gone", "deleted"].map((x) => ({ value: x, label: `${pageState(x)[0]} (${counts[x] ?? 0})` }))]} />
        <FilterSelect label="Days" value={undated} onChange={set("undated")} options={[{ value: "", label: "With and without a day" }, { value: "yes", label: "Only without a day" }]} />
        <label className="row small" style={{ gap: "0.4rem" }}>From <input className="input" type="date" value={from} onChange={(e) => set("from")(e.target.value)} /></label>
        <label className="row small" style={{ gap: "0.4rem" }}>To <input className="input" type="date" value={to} onChange={(e) => set("to")(e.target.value)} /></label>
      </FilterRow>
      {source ? <div className="card-body" style={{ paddingBottom: 0 }}><Muted>Only the pages of one source. <button type="button" className="btn btn-sm btn-ghost" onClick={() => set("source")("")}>Show every source</button></Muted></div> : null}
      {a.done || a.error ? <div className="card-body"><Outcome a={a} testId="library" /></div> : null}
      <SectionGate state={s.state} retry={s.retry} what="The pages" testId="library-gate">
        {(d) => (
          <>
            {d.pages.length ? d.pages.map((p) => <PageRow key={p.document_id} p={p} may={d.may_change} chosen={chosen} onChosen={setChosen} onOpen={() => setOpen(p.document_id)} />) : <div className="card-body"><EmptyState icon="file" title={any ? "No page fits these filters" : "No page was found yet"}>{any ? undefined : <><Link href={pathOf("backfill")}>Read the history</Link> to fill this library.</>}</EmptyState></div>}
            {d.total > PAGE ? <div className="card-body"><Pager total={d.total} limit={PAGE} offset={offset} onChange={setOffset} /></div> : null}
            {chosen.length ? (
              <div className="co-chosen" data-testid="library-chosen">
                <strong role="status">{plural(chosen.length, "page", "pages")} chosen</strong>
                <button type="button" className="btn btn-sm btn-primary" disabled={a.busy || chosen.length > 50} onClick={() => { a.reset(); setAsks(true); }} data-testid="library-model">Let a model read them…</button>
                <button type="button" className="btn btn-sm" onClick={() => setChosen([])}>Choose none</button>
                {chosen.length > 50 ? <span className="field-error">At most 50 pages at once.</span> : null}
              </div>
            ) : null}
          </>
        )}
      </SectionGate>
      {open ? <PageDetails key={open} c={c} id={open} may={!!s.state.data?.may_change} onChanged={() => { s.refresh(); c.refresh(); }} onClose={() => setOpen(null)} /> : null}
      {asks ? <ModelDialog c={c} n={chosen.length} a={a} onClose={() => setAsks(false)} onSend={(most, code) => void a.go(async () => {
        const o = await c.api.orderModel({ document_ids: chosen, max_microcredits: most, code: code || null });
        return `${o.state === "done" ? `The pages were read. ${plural(o.statements, "statement waits", "statements wait")} for review.` : "The order was given."}${o.real ? "" : " A stand-in answered; nothing was paid."}`;
      }).then((ok) => { if (ok) { setAsks(false); setChosen([]); } })} /> : null}
    </Section>
  );
}

const readable = (p: CiPage) => p.state === "read" && !p.same_as;

function PageRow({ p, may, chosen, onChosen, onOpen }: { p: CiPage; may: boolean; chosen: string[]; onChosen: (x: string[]) => void; onOpen: () => void }) {
  const [word, tone] = pageState(p.state), name = p.title ?? p.url;
  return (
    <article className={may ? "co-item" : "co-item is-plain"} data-chosen={chosen.includes(p.document_id)} data-testid="page-row" data-state={p.state}>
      {may ? <Pick id={p.document_id} label={`Choose the page ${name}`} chosen={chosen} onChange={onChosen} disabled={!readable(p)} /> : null}
      <div className="co-body">
        <div className="row" style={{ gap: "0.5rem", flexWrap: "wrap" }}><strong>{name}</strong> <StateTag state={tone}>{word}</StateTag> {p.synthetic ? <SyntheticLabel /> : null}</div>
        <Facts items={[["Source", p.source], ["Published", published(p)], ["Collected", at(p.collected_at)], ["Address", <Away key="a" url={p.url} />], ["Statements", p.statements], p.version > 1 ? ["Versions", p.version] : null]} />
        {p.state_why ? <Muted>{whyText(p.state_why)}</Muted> : null}
        {p.flags?.includes("instruction_like") ? <Muted>{FLAG("instruction_like")}</Muted> : null}
        <div><button type="button" className="btn btn-sm" onClick={onOpen} aria-label={`Open ${name}`} data-testid="page-open">Open</button></div>
      </div>
    </article>
  );
}

function PageDetails({ c, id, may, onChanged, onClose }: { c: Ctx; id: string; may: boolean; onChanged: () => void; onClose: () => void }) {
  const s = useSandbox<CiPageOne>(c.mode, useCallback(() => c.api.page(id), [c.api, id]));
  const a = useDo(s.refresh, onChanged);
  const [drop, setDrop] = useState(false);
  const p = s.state.data;
  return (
    <Drawer title={p?.title ?? "Page"} subtitle={p ? p.source : undefined} onClose={onClose} testId="page-details"
      foot={may && p && p.state !== "deleted" ? <button type="button" className="btn btn-danger" disabled={a.busy} onClick={() => { a.reset(); setDrop(true); }} data-testid="page-remove">Remove this page…</button> : undefined}>
      <SectionGate state={s.state} retry={s.retry} what="The page" testId="page-gate">
        {(d) => (
          <>
            <Outcome a={a} testId="page" />
            <Facts items={[["Address", <Away key="a" url={d.url} />], ["Kind of source", categoryText(d.category)], ["Published", published(d)], ["Changed", d.modified_at ? dateText(d.modified_at) : null], ["Found", at(d.discovered_at)], ["Collected", at(d.collected_at)], ["Looked at last", at(d.checked_at)], ["Language", d.language], ["Statements", d.statements ? <Link key="s" href={`${pathOf("facts")}?page=${d.document_id}`}>{d.statements}</Link> : 0]]} />
            {d.state_why ? <Notice>{whyText(d.state_why)}</Notice> : null}
            {d.same_as ? <Muted>The same text stands in another page. Its statements are counted there once.</Muted> : null}
            {d.versions.map((v, i) => (
              <details key={v.version} open={i === 0}>
                <summary>{i === 0 ? "The words of the page" : `Version ${v.version}`}, collected {formatUtc(v.collected_at)}</summary>
                {/* collected words: shown as plain text, whatever they say */}
                <pre className="co-text" tabIndex={0} aria-label={`Words of version ${v.version}`} data-testid="page-text">{v.text}</pre>
                {v.cut_off || v.truncated ? <Muted>Only the beginning is shown.</Muted> : null}
              </details>
            ))}
            {may && d.state === "read" ? <AddFact busy={a.busy} onSend={(b) => a.go(async () => { await c.api.addFact(id, b); return "The statement waits for review by another person."; })} /> : null}
          </>
        )}
      </SectionGate>
      {drop ? (
        <ReasonDialog title="Remove this page?" confirmLabel="Remove it for good" tone="danger" busy={a.busy} onCancel={() => setDrop(false)} testId="page-remove-dialog"
          onConfirm={(r) => void a.go(async () => { const x = await c.api.removePage(id, r); return `The page is removed with ${plural(x.statements, "statement", "statements")}.${x.pieces_held ? ` ${plural(x.pieces_held, "library entry is", "library entries are")} out of use.` : ""}`; }).then(() => setDrop(false))}>
          <p>This cannot be undone. Its words are deleted, and every statement from it is out of use at once.</p>
        </ReasonDialog>
      ) : null}
    </Drawer>
  );
}

function AddFact({ busy, onSend }: { busy: boolean; onSend: (b: CiFactIn) => Promise<boolean> }) {
  const start = { kind: "statement", statement: "", quote: "", subject: "", from: "", to: "" };
  const [f, setF] = useState(start);
  const set = (k: keyof typeof start) => (v: string) => setF((x) => ({ ...x, [k]: v }));
  const ok = f.statement.trim().length >= 10 && f.quote.trim().length >= 10 && (!f.to || (!!f.from && f.to >= f.from));
  return (
    <details data-testid="fact-add">
      <summary>Write down a statement from this page</summary>
      <form className="stack" style={{ marginTop: "0.6rem" }} onSubmit={(e) => { e.preventDefault(); void onSend({ kind: f.kind as CiFactIn["kind"], statement: f.statement.trim(), quote: f.quote.trim(), subject: f.subject.trim() || null, event_from: f.from || null, event_to: f.to || f.from || null }).then((done) => { if (done) setF(start); }); }}>
        <Text label="Statement in your words" area max={600} value={f.statement} onChange={set("statement")} testId="fact-statement" />
        <Text label="The words of the page that say it" area max={1000} value={f.quote} onChange={set("quote")} hint="Copy them from above, letter by letter. The server checks it." testId="fact-quote" />
        <div className="form-grid">
          <Choice label="Kind" value={f.kind} options={Object.entries(KIND)} onChange={set("kind")} /><Text label="About" value={f.subject} onChange={set("subject")} max={120} />
          <Text label="Happened on" type="date" value={f.from} onChange={set("from")} hint="Leave it empty when the page names no day." /><Text label="Until" type="date" value={f.to} onChange={set("to")} />
        </div>
        <div><button type="submit" className="btn btn-primary" disabled={busy || !ok} data-testid="fact-send">Send it to review</button></div>
      </form>
    </details>
  );
}

function ModelDialog({ c, n, a, onSend, onClose }: { c: Ctx; n: number; a: ReturnType<typeof useDo>; onSend: (most: number, code: string) => void; onClose: () => void }) {
  const s = useSandbox<CiModel>(c.mode, useCallback(() => c.api.model(), [c.api]));
  const [most, setMost] = useState("");
  const [code, setCode] = useState("");
  const m = s.state.data, micro = /^\d+$/.test(most) ? Number(most) : 0;
  return (
    <ConfirmDialog title={`Let a model read ${plural(n, "page", "pages")}?`} confirmLabel="Give the order" busy={a.busy} confirmDisabled={!m || !!m.closed_because || (!m.simulated && !micro)} onCancel={onClose} onConfirm={() => onSend(micro, code.trim())} testId="model-dialog">
      <SectionGate state={s.state} retry={s.retry} what="The limits" testId="model-dialog-state">
        {(d) => (
          <div className="stack">
            <p style={{ margin: 0 }}>It only proposes statements. Each one waits for a person.</p>
            {d.simulated ? <Notice>Here a stand-in answers instead of a model. Nothing is paid.</Notice> : d.closed_because ? <Notice tone="warn">{sentence(d.closed_because)} <Link href={pathOf("budgets")}>Set a limit</Link></Notice> : (
              <>
                <Labelled label="It may cost at most (credits)" hint={`${d.average_page_microcredits === null ? "" : `Estimated: about ${microcredits(d.average_page_microcredits * n)}, from the pages read so far. `}Used this month: ${microcredits(d.used_microcredits)} of ${microcredits(d.month_microcredits)}.`}>{(id, by) => <CreditsInput id={id} aria-describedby={by} value={most} onChange={setMost} data-testid="model-most" />}</Labelled>
                <Text label="Code of your second step" value={code} onChange={setCode} max={12} hint="Only when you are asked for it." />
              </>
            )}
            {a.error ? <Outcome a={a} testId="model" /> : null}
          </div>
        )}
      </SectionGate>
    </ConfirmDialog>
  );
}

// ---- statements ---------------------------------------------------------------------------------------------------------------------------
export function Review({ c }: { c: Ctx }) {
  const [state, setState] = useState<"waiting" | "held">("waiting");
  const { f, set, offset, setOffset, clear, any } = useFilters({ kind: "", category: "", q: "" });
  const { kind, category, q } = f;
  const s = useSandbox<CiFacts>(c.mode, useCallback(() => c.api.facts({ state, kind, category, q, offset }), [c.api, state, kind, category, q, offset]));
  const a = useDo(s.refresh, c.refresh);
  const [chosen, setChosen] = useState<CiFact[]>([]);
  const [ask, setAsk] = useState<"approve" | "refuse" | null>(null);
  const [last, setLast] = useState<{ r: CiDecisions; of: CiFact[] } | null>(null);
  const counts = s.state.data?.counts ?? c.status.statements;
  const left = last?.r.results.filter((x) => !x.done) ?? [];
  const pick = (all: CiFact[]) => (ids: string[]) => { setLast(null); a.reset(); setChosen(ids.map((id) => chosen.find((x) => x.fact_id === id) ?? all.find((x) => x.fact_id === id)!)); };
  return (
    <Section title="Statements that wait for a person" note="Read the quote and its source, tick the statements you judged, and decide about those." testId="review">
      <div className="card-body stack">
        <div><Segments label="Which statements" value={state} onChange={(v) => { setState(v); setOffset(0); }} testId="review-state" options={[{ id: "waiting", label: `Waiting (${counts.waiting ?? 0})` }, { id: "held", label: `Held back (${counts.held ?? 0})` }]} /></div>
        {state === "held" ? <Muted>Something about these needs a closer look, for example words that speak to a program. Approving one needs a note.</Muted> : null}
        <Outcome a={a} testId="review" />
        {left.length ? (
          <Notice tone="warn"><strong>{plural(left.length, "statement was", "statements were")} not decided.</strong>
            <ul style={{ margin: 0 }} data-testid="review-left">{left.map((x) => <li key={x.fact_id}>{last?.of.find((y) => y.fact_id === x.fact_id)?.statement ?? "A statement"}: {notDecided(x.why)}.</li>)}</ul>
          </Notice>
        ) : null}
      </div>
      <FilterRow count={s.state.data ? plural(s.state.data.total, "statement", "statements") : undefined} onReset={any ? clear : undefined}>
        <SearchBox key={q ? "s" : "e"} label="Search statements" value={q} onSearch={set("q")} />
        <FilterSelect label="Kind" value={kind} onChange={set("kind")} options={options("Every kind", KIND)} />
        <FilterSelect label="Kind of source" value={category} onChange={set("category")} options={options("Every kind of source", CATEGORY)} />
      </FilterRow>
      <SectionGate state={s.state} retry={s.retry} what="The statements" testId="review-gate">
        {(d) => (
          <>
            {d.may_change ? null : <div className="card-body"><LooksOnly what="An editor of the brand or an administrator of the client decides." /></div>}
            {d.facts.length ? d.facts.map((x) => (
              <article key={x.fact_id} className={d.may_change ? "co-item" : "co-item is-plain"} data-testid="review-row" data-chosen={chosen.some((y) => y.fact_id === x.fact_id)}>
                <Statement f={x} pick={d.may_change ? <Pick id={x.fact_id} label={`Choose: ${x.statement}`} chosen={chosen.map((y) => y.fact_id)} onChange={pick(d.facts)} disabled={!x.may_decide} /> : undefined}>
                  {d.may_change && !x.may_decide ? <Muted>{x.stale_since ? "Its page says something else now, so it cannot be decided." : "You added it, so another person decides."}</Muted> : null}
                </Statement>
              </article>
            )) : <div className="card-body"><EmptyState icon="check" title={any ? "Nothing fits these filters" : "Nothing waits here"}>{any ? undefined : "New statements arrive when pages are read."}</EmptyState></div>}
            {d.total > PAGE ? <div className="card-body"><Pager total={d.total} limit={PAGE} offset={offset} onChange={setOffset} /></div> : null}
            {chosen.length ? (
              <div className="co-chosen" data-testid="review-chosen">
                <strong role="status">{plural(chosen.length, "statement", "statements")} chosen</strong>
                <button type="button" className="btn btn-sm btn-success" disabled={a.busy || chosen.length > MOST_CHOSEN} onClick={() => setAsk("approve")} data-testid="review-approve">Approve the chosen…</button>
                <button type="button" className="btn btn-sm btn-danger" disabled={a.busy || chosen.length > MOST_CHOSEN} onClick={() => setAsk("refuse")} data-testid="review-refuse">Refuse the chosen…</button>
                <button type="button" className="btn btn-sm" onClick={() => setChosen([])}>Choose none</button>
                {chosen.length > MOST_CHOSEN ? <span className="field-error">At most {MOST_CHOSEN} at once.</span> : null}
              </div>
            ) : null}
          </>
        )}
      </SectionGate>
      {ask ? <Decide what={ask} of={chosen} busy={a.busy} onClose={() => setAsk(null)} onSend={(note) => void a.go(async () => {
        const r = await c.api.decide({ fact_ids: chosen.map((x) => x.fact_id), decision: ask, note: note || null });
        setLast({ r, of: chosen });
        setChosen([]);
        return r.decided ? decidedText(r) : undefined;
      }).then(() => setAsk(null))} /> : null}
    </Section>
  );
}

function Decide({ what, of, busy, onSend, onClose }: { what: "approve" | "refuse"; of: CiFact[]; busy: boolean; onSend: (note: string) => void; onClose: () => void }) {
  const [note, setNote] = useState("");
  const held = what === "approve" && of.some((x) => x.state === "held");
  return (
    <ConfirmDialog title={`${what === "approve" ? "Approve" : "Refuse"} ${plural(of.length, "statement", "statements")}?`} confirmLabel={what === "approve" ? "Approve these" : "Refuse these"} confirmTone={what === "approve" ? "success" : "danger"} busy={busy} confirmDisabled={held && !note.trim()} onCancel={onClose} onConfirm={() => onSend(note.trim())} testId="review-dialog">
      <div className="stack">
        <ul style={{ margin: 0, maxHeight: "16rem", overflow: "auto" }} data-testid="review-dialog-list">{of.map((x) => <li key={x.fact_id}>{x.statement} <span className="small muted">({x.source})</span></li>)}</ul>
        <p style={{ margin: 0 }}>{what === "approve" ? "Answers and content may use them, with their source." : "They are not used. The same words are not proposed again."}</p>
        <Text label={held ? "Why you approve what was held back" : "Note"} area max={1000} value={note} onChange={setNote} hint={held ? "Needed, because at least one was held back." : "You can leave it empty."} testId="review-note" />
      </div>
    </ConfirmDialog>
  );
}

const STATES = ["approved", "waiting", "held", "refused", "revoked"];

export function StatementsPage({ c }: { c: Ctx }) {
  const p = useSearchParams();
  const { f, set, offset, setOffset, clear, any } = useFilters({ state: p.get("state") ?? "", kind: p.get("kind") ?? "", category: "", subject: p.get("subject") ?? "", topic: p.get("topic") ?? "", document: p.get("page") ?? "", q: p.get("q") ?? "", from: "", to: "" });
  const { state, kind, category, subject, topic, document, q, from, to } = f;
  const s = useSandbox<CiFacts>(c.mode, useCallback(() => c.api.facts({ state, kind, category, subject, topic, document_id: document, q, date_from: from, date_to: to, offset }), [c.api, state, kind, category, subject, topic, document, q, from, to, offset]));
  const a = useDo(s.refresh, c.refresh);
  const [back, setBack] = useState<CiFact | null>(null);
  const counts = s.state.data?.counts ?? {};
  return (
    <>
      <Section title="Statements" testId="facts" right={<Next c={c} href="/intelligence/claims">Claims in content</Next>}>
        <FilterRow count={s.state.data ? plural(s.state.data.total, "statement", "statements") : undefined} onReset={any ? clear : undefined}>
          <SearchBox key={q ? "s" : "e"} label="Search statements" value={q} onSearch={set("q")} />
          <FilterSelect label="State" value={state} onChange={set("state")} testId="facts-state" options={[{ value: "", label: "Every state" }, ...STATES.map((x) => ({ value: x, label: `${factState(x)[0]} (${counts[x] ?? 0})` }))]} />
          <FilterSelect label="Kind" value={kind} onChange={set("kind")} options={options("Every kind", KIND)} />
          <FilterSelect label="Kind of source" value={category} onChange={set("category")} options={options("Every kind of source", CATEGORY)} />
          <label className="row small" style={{ gap: "0.4rem" }}>Happened from <input className="input" type="date" value={from} onChange={(e) => set("from")(e.target.value)} /></label>
          <label className="row small" style={{ gap: "0.4rem" }}>to <input className="input" type="date" value={to} onChange={(e) => set("to")(e.target.value)} /></label>
        </FilterRow>
        {([["subject", `Only about ${subject}.`], ["topic", `Only statements that name ${topic}.`], ["document", "Only statements from one page."]] as const).map(([k, words]) => f[k] ? <div key={k} className="card-body" style={{ paddingBottom: 0 }}><Muted>{words} <button type="button" className="btn btn-sm btn-ghost" onClick={() => set(k)("")}>Show everything</button></Muted></div> : null)}
        {a.done || a.error ? <div className="card-body"><Outcome a={a} testId="facts" /></div> : null}
        <SectionGate state={s.state} retry={s.retry} what="The statements" testId="facts-gate">
          {(d) => (
            <>
              {d.facts.length ? d.facts.map((x) => (
                <article key={x.fact_id} className="co-item is-plain" data-testid="fact-row" data-state={x.state} data-fact={x.fact_id}>
                  <Statement f={x}>
                    {x.decided_by ? <Muted>Decided by {x.decided_by}, {at(x.decided_at)}{x.decision_note ? `: ${x.decision_note}` : ""}{x.state === "approved" ? `. Good until ${at(x.good_until)}` : ""}</Muted> : null}
                    {d.may_change && x.state === "approved" ? <div><button type="button" className="btn btn-sm btn-danger" disabled={a.busy} aria-label={`Take back: ${x.statement}`} onClick={() => { a.reset(); setBack(x); }} data-testid="fact-revoke">Take back…</button></div> : null}
                    {x.state === "waiting" || x.state === "held" ? <div><Link className="btn btn-sm" href={pathOf("review")}>Go to the review</Link></div> : null}
                  </Statement>
                </article>
              )) : <div className="card-body"><EmptyState title={any ? "Nothing fits these filters" : "No statement was found yet"} /></div>}
              {d.total > PAGE ? <div className="card-body"><Pager total={d.total} limit={PAGE} offset={offset} onChange={setOffset} /></div> : null}
            </>
          )}
        </SectionGate>
        {back ? (
          <ReasonDialog title="Take this statement back?" confirmLabel="Take it back" tone="danger" busy={a.busy} onCancel={() => setBack(null)} testId="revoke-dialog"
            onConfirm={(r) => void a.go(async () => { const x = await c.api.revoke(back.fact_id, r); return `The statement is taken back. Answers do not use it any more.${x.pieces_held ? ` ${plural(x.pieces_held, "library entry is", "library entries are")} out of use.` : ""}`; }).then(() => setBack(null))}>
            <p>{back.statement}</p>
            <p>Answers and new content stop using it at once. This cannot be undone.</p>
          </ReasonDialog>
        ) : null}
      </Section>
      <Contradictions c={c} />
    </>
  );
}

function Contradictions({ c }: { c: Ctx }) {
  const s = useSandbox<CiContradictions>(c.mode, useCallback(() => c.api.contradictions(), [c.api]));
  return (
    <Section title="Statements that do not agree" note="Fixed rules find them. Which one is right is for a person to say." testId="contradictions">
      <SectionGate state={s.state} retry={s.retry} what="The comparison" testId="contradictions-gate">
        {(d) => d.pairs.length ? (
          <ul className="co-line">
            {d.pairs.map((p) => (
              <li key={`${p.one.fact_id}${p.other.fact_id}`} className="stack" data-testid="contradiction">
                <strong>{sentence(p.why)}</strong>
                {[p.one, p.other].map((x) => <div key={x.fact_id} className="co-item is-plain" style={{ padding: "0.4rem 0" }}><Statement f={x} /></div>)}
              </li>
            ))}
            {d.more ? <li><Muted>There may be more. At most 100 pairs are shown, from the newest 20,000 statements.</Muted></li> : null}
          </ul>
        ) : <div className="card-body"><EmptyState icon="check" title="The rules found no statements that disagree" /></div>}
      </SectionGate>
    </Section>
  );
}

// ---- questions ----------------------------------------------------------------------------------------------------------------------------
export function AskKnowledge({ c }: { c: Ctx }) {
  const [q, setQ] = useState("");
  const [r, setR] = useState<CiAnswers | null>(null);
  const gaps = useSandbox<CiGaps>(c.mode, useCallback(() => c.api.gaps(), [c.api]));
  const a = useDo(gaps.refresh, c.refresh);
  const mayAsk = gaps.state.data?.may_ask ?? !c.looksOnly;
  const ask = (text: string) => { setR(null); setQ(text); void a.go(async () => { setR(await c.api.ask(text.trim())); }); };
  return (
    <>
      <Section title="Your question" testId="ask" right={<Next c={c} href="/intelligence/playground">Test the whole library</Next>}>
        <div className="card-body stack">
          {!mayAsk ? <LooksOnly what="Only people of this brand or client can ask. A question is kept when nothing answers it." /> : (
            <form className="stack" onSubmit={(e) => { e.preventDefault(); if (q.trim().length >= 3) ask(q); }}>
              <Text label="Ask about the company" value={q} onChange={setQ} max={500} hint="Name a year to get statements from that year only." testId="ask-text" />
              <div><button type="submit" className="btn btn-primary" disabled={a.busy || q.trim().length < 3} data-testid="ask-send">{a.busy ? "Looking…" : "Ask"}</button></div>
            </form>
          )}
          <Outcome a={a} testId="ask" />
        </div>
      </Section>
      {r ? <Answer r={r} /> : null}
      <Section title="Questions without an answer" note="Each one says what could be researched next." testId="gaps">
        <SectionGate state={gaps.state} retry={gaps.retry} what="The questions" testId="gaps-gate">
          {(d) => d.gaps.length ? (
            <ul className="co-line">
              {d.gaps.map((g) => (
                <li key={g.gap_id} className="stack" style={{ gap: "0.4rem", overflowWrap: "anywhere" }} data-testid="gap">
                  <strong>{g.question}</strong>
                  <Muted>{sentence(g.why)} Asked {plural(g.times, "time", "times")}, last {formatUtc(g.updated_at)}.</Muted>
                  <div className="btn-row">
                    {!mayAsk ? null : <button type="button" className="btn btn-sm" disabled={a.busy} aria-label={`Ask again: ${g.question}`} onClick={() => ask(g.question)}>Ask again</button>}
                    {d.may_change ? <button type="button" className="btn btn-sm" disabled={a.busy} aria-label={`Close it: ${g.question}`} onClick={() => void a.go(async () => { await c.api.dismiss(g.gap_id); return "The question is closed."; })} data-testid="gap-dismiss">Close it</button> : null}
                  </div>
                </li>
              ))}
            </ul>
          ) : <div className="card-body"><EmptyState icon="check" title="No question is open" /></div>}
        </SectionGate>
      </Section>
    </>
  );
}

function Answer({ r }: { r: CiAnswers }) {
  const time = r.period ? `${dateText(r.period.from)} to ${dateText(r.period.to)}` : null;
  return (
    <Section title={r.answered ? "What approved statements say" : "No approved statement answers this"} note={r.question} testId="answer">
      {r.answered ? (
        <>
          <ol className="co-line" role="status">{r.statements.map((x) => <li key={x.fact_id}><Cited x={x} /></li>)}</ol>
          <div className="card-body"><Muted>{time ? `Only statements about ${time}. ` : ""}{r.at_another_time ? `${plural(r.at_another_time, "more statement fits", "more statements fit")}, but about another time or an unknown day. ` : ""}No model wrote this answer.</Muted></div>
        </>
      ) : (
        <div className="card-body" role="status"><EmptyState icon="search" title="Nothing is made up here">{sentence(r.why ?? "no approved statement answers this")}{r.gap_id ? " The question is kept below." : ""}</EmptyState></div>
      )}
    </Section>
  );
}

function Cited({ x }: { x: CiAnswer }) {
  return (
    <div className="stack" style={{ gap: "0.4rem", overflowWrap: "anywhere" }} data-testid="citation">
      <div className="row" style={{ gap: "0.5rem", flexWrap: "wrap" }}><strong>{x.statement}</strong> <span className="pill">{kindText(x.kind)}</span> {x.synthetic ? <SyntheticLabel /> : null}</div>
      <blockquote className="co-quote">{x.quote}</blockquote>
      <Facts items={[["Source", <Away key="s" url={x.url}>{x.source}</Away>], ["Page", x.page_title], ["Happened", happened(x)], ["Published", published(x)], ["Collected", at(x.collected_at)], ["Confidence", `${x.confidence} of 100, by fixed rules`], ["Stands in", plural(x.places, "place", "places")], ["Good until", at(x.good_until)]]} />
    </div>
  );
}
