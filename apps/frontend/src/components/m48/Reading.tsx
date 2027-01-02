"use client";

/** Historical Backfill, Live Collection Progress, Collection Errors and Coverage, Data Freshness and Health (Mission 48, PROPOSED ADR-0089). Progress is counted in parts and pages; nothing is estimated. */
import Link from "next/link";
import { useCallback, useState } from "react";
import type { CiBatch, CiBatches, CiCoverage, CiFacts, CiJob, CiJobs, CiProfileRead, CiSources } from "../../contracts/generated";
import { PAGE, ended, isOpen, jobState, jobText, partName, partState, pathOf, plural, sentence, stepText, whyText } from "../../lib/company-client";
import { formatUtc, humanize } from "../../lib/format";
import { dateText } from "../../lib/studio-client";
import { usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { Pager, ReasonDialog } from "../m37/common";
import { Kv, SectionGate } from "../m41/common";
import { Text } from "../m47/parts";
import { DataTable, FilterRow, FilterSelect, StateTag } from "../ui/kit";
import { EmptyState, KpiCard, Notice } from "../ui/primitives";
import { Bars, Facts, LooksOnly, Muted, Outcome, Section, Statement, at, useDo, type Ctx } from "./parts";

const PARTS = 50;
/** The last day of a work: its end is the first moment after it. */
const lastDay = (end: string) => dateText(new Date(new Date(end).getTime() - 1).toISOString());

/** The works of this company, read again while one of them is open and the page is seen. */
function useWork(c: Ctx) {
  const s = useSandbox<CiJobs>(c.mode, useCallback(() => c.api.work(), [c.api]));
  usePoll(s.poll, c.every, !!s.state.data?.jobs.some(isOpen));
  return { ...s, a: useDo(s.refresh, c.refresh) };
}

export function Backfill({ c }: { c: Ctx }) {
  const w = useWork(c);
  const p = useSandbox<CiProfileRead>(c.mode, useCallback(() => c.api.profile(), [c.api]));
  const src = useSandbox<CiSources>(c.mode, useCallback(() => c.api.sources({ state: "approved", limit: 200 }), [c.api]));
  return (
    <SectionGate state={p.state} retry={p.retry} what="The range" testId="backfill-profile">
      {(d) => (
        <SectionGate state={w.state} retry={w.retry} what="The work" testId="backfill-state">
          {(jobs) => {
            const past = jobs.jobs.filter((j) => j.kind === "history"), going = past.find(isOpen);
            return (
              <>
                {d.profile && jobs.may_change ? (
                  <Section title="Read the history" note="Every part is read once. What was read before is not read again." testId="backfill">
                    <div className="card-body stack">
                      {going ? <Notice><span data-testid="backfill-open">A history is open. Pause it, go on with it or cancel it below before you start another one.</span></Notice> : <StartForm key={d.profile.version} range={d.profile.range} src={src.state.data} busy={w.a.busy} onStart={(b) => void w.a.go(async () => {
                        const j = await c.api.start({ kind: "history", ...b });
                        return `The history has started with ${plural(j.parts_total, "part", "parts")}. ${c.status.collecting ? "You can leave this page; it goes on." : "It waits until collection is switched on here."}`;
                      })} />}
                      <Outcome a={w.a} testId="work" />
                    </div>
                  </Section>
                ) : null}
                {!jobs.may_change ? <LooksOnly what="An editor of the brand or an administrator of the client starts and stops the work." /> : null}
                <Section title="Histories" testId="backfill-list">
                  {past.length ? <ul className="co-line">{past.map((j) => <Work key={j.job_id} j={j} may={jobs.may_change} c={c} a={w.a} />)}</ul> : <div className="card-body"><EmptyState title="No history was read yet">{c.status.sources.approved ? "Choose the days above and start." : "First let a person approve a source."}</EmptyState></div>}
                </Section>
              </>
            );
          }}
        </SectionGate>
      )}
    </SectionGate>
  );
}

function StartForm({ range, src, busy, onStart }: { range: { from: string; to: string }; src: CiSources | null; busy: boolean; onStart: (b: { date_from: string | null; date_to: string | null; source_ids: string[]; max_pages: number | null }) => void }) {
  const [from, setFrom] = useState(range.from);
  const [to, setTo] = useState(range.to);
  const [only, setOnly] = useState<string[]>([]);
  const [most, setMost] = useState("");
  const wrong = !from || !to ? "Choose both days." : to < from ? "The last day is before the first one." : from > range.to || to < range.from ? "These days are outside the range of the profile." : most && !(Number(most) >= 1 && Number(most) <= 1_000_000) ? "The number of pages is from 1 to 1,000,000." : null;
  return (
    <form className="stack" onSubmit={(e) => { e.preventDefault(); if (!wrong) onStart({ date_from: from === range.from ? null : from, date_to: to === range.to ? null : to, source_ids: only, max_pages: most ? Number(most) : null }); }}>
      <div className="form-grid">
        <Text label="From" type="date" value={from} onChange={setFrom} testId="backfill-from" hint={`The profile starts on ${dateText(range.from)}.`} />
        <Text label="To" type="date" value={to} onChange={setTo} testId="backfill-to" hint={`The profile ends on ${dateText(range.to)}.`} />
        <Text label="At most this many pages" type="number" value={most} onChange={setMost} hint="Empty means the limit of the profile." testId="backfill-pages" />
      </div>
      {src && src.sources.length > 1 ? (
        <details><summary>Only some sources{only.length ? ` (${only.length} chosen)` : ""}</summary>
          <div className="stack" style={{ gap: "0.3rem", marginTop: "0.5rem" }}>{src.sources.map((s) => <label key={s.source_id} className="check-row"><input type="checkbox" checked={only.includes(s.source_id)} onChange={(e) => setOnly(e.target.checked ? [...only, s.source_id] : only.filter((x) => x !== s.source_id))} /> <span>{s.name}</span></label>)}</div>
          <Muted>Nothing chosen means every approved source.</Muted>
        </details>
      ) : null}
      <div className="btn-row" style={{ alignItems: "center" }}>
        <button type="submit" className="btn btn-primary" disabled={busy || !!wrong || !src?.sources.length} data-testid="backfill-start">{busy ? "Starting…" : "Start reading the history"}</button>
        {wrong ? <span className="field-error" role="status">{wrong}</span> : src && !src.sources.length ? <Muted>No source is approved yet. <Link href={pathOf("sources")}>Go to the sources</Link></Muted> : null}
      </div>
    </form>
  );
}

const SAID: Record<string, string> = { listed: "listed", new: "new", read: "read", same: "the same text elsewhere", changed: "changed", unchanged: "unchanged", statements: "statements found", candidates: "new addresses", failed: "failed", outside: "outside the range", skipped: "left out", gone: "gone", lists_not_read: "lists not read", over_limit: "over the limit", found: "left to read" };
const counted = (x: Record<string, number>) => Object.entries(x).filter(([, n]) => n > 0).map(([k, n]) => `${n} ${SAID[k] ?? humanize(k).toLowerCase()}`).join(", ") || "nothing yet";

function Work({ j, may, c, a, open = false }: { j: CiJob; may: boolean; c: Ctx; a: ReturnType<typeof useDo>; open?: boolean }) {
  const [ask, setAsk] = useState<"pause" | "go_on" | "cancel" | null>(null);
  const [shown, setShown] = useState(open);
  const [word, tone] = jobState(j.state);
  const go = isOpen(j), done = ended(j), failed = j.parts.failed ?? 0;
  const act = (what: "pause" | "go_on" | "cancel", reason: string) => a.go(async () => { await c.api.changeWork(j.job_id, what, reason); return { pause: "Paused. The page that is being read is still finished.", go_on: "It goes on where it stopped.", cancel: "Cancelled. What was read stays." }[what]; }).then(() => setAsk(null));
  return (
    <li className="stack" style={{ gap: "0.6rem" }} data-testid="work" data-state={j.state} data-job={j.job_id}>
      <div className="row" style={{ gap: "0.5rem", flexWrap: "wrap" }}><strong>{jobText(j.kind)}</strong> <StateTag state={tone}>{word}</StateTag> <span className="small muted">{dateText(j.window_start)} to {lastDay(j.window_end)}</span></div>
      <div className="stack" style={{ gap: "0.3rem" }}>
        <div className="small" data-testid="work-parts">{done} of {plural(j.parts_total, "part has", "parts have")} ended{failed ? `, ${failed} failed` : ""}{j.parts.running ? `, ${j.parts.running} being read now` : ""}</div>
        <progress className="co-progress" max={Math.max(1, j.parts_total)} value={done} aria-label={`Parts that have ended: ${done} of ${j.parts_total}`} />
      </div>
      <Facts items={[
        ["Pages asked for", `${j.pages_used.toLocaleString("en")}, at most ${j.max_pages.toLocaleString("en")}`], ["Started", `${formatUtc(j.created_at)}, ${j.started_how === "schedule" ? "by the schedule" : `by ${j.created_by}`}`],
        j.finished_at ? ["Ended", formatUtc(j.finished_at)] : ["Last change", formatUtc(j.updated_at)], j.reason ? ["Reason", `${j.reason}${j.changed_by ? ` (${j.changed_by})` : ""}`] : null,
      ]} />
      {j.state === "budget" ? <Notice tone="warn">The number of pages is used up. Go on in the next month, or raise the limit under <Link href={pathOf("budgets")}>Research Budgets and Usage</Link> first.</Notice> : null}
      <div className="btn-row">
        {may && (j.state === "running" || j.state === "budget") ? <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => setAsk("pause")} data-testid="work-pause">Pause…</button> : null}
        {may && (j.state === "paused" || j.state === "budget") ? <button type="button" className="btn btn-sm btn-primary" disabled={a.busy} onClick={() => setAsk("go_on")} data-testid="work-go-on">Go on…</button> : null}
        {may && go ? <button type="button" className="btn btn-sm btn-danger" disabled={a.busy} onClick={() => setAsk("cancel")} data-testid="work-cancel">Cancel…</button> : null}
        {may && failed && j.state !== "cancelled" ? <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => void a.go(async () => { await c.api.retry(j.job_id); return "The failed parts are tried again."; })} data-testid="work-retry">Try {failed === 1 ? "the failed part" : `${failed} failed parts`} again</button> : null}
        <button type="button" className="btn btn-sm btn-ghost" aria-expanded={shown} onClick={() => setShown(!shown)} data-testid="work-open">{shown ? "Hide the parts" : "Show the parts"}</button>
      </div>
      {shown ? <Parts j={j} c={c} /> : null}
      {ask ? (
        <ReasonDialog title={{ pause: "Pause this work?", go_on: "Go on with this work?", cancel: "Cancel this work?" }[ask]} confirmLabel={{ pause: "Pause it", go_on: "Go on", cancel: "Cancel it" }[ask]} tone={ask === "cancel" ? "danger" : "primary"} busy={a.busy} testId="work-dialog" onCancel={() => setAsk(null)} onConfirm={(r) => void act(ask, r)}>
          <p>{{ pause: "No further page is begun. It can go on later where it stopped.", go_on: "Parts that have ended are not read again.", cancel: "The parts that are left are not read. What was read stays." }[ask]}</p>
        </ReasonDialog>
      ) : null}
    </li>
  );
}

function Parts({ j, c }: { j: CiJob; c: Ctx }) {
  const [state, setState] = useState("");
  const [from, setFrom] = useState(0);
  const id = j.job_id;
  const s = useSandbox<CiBatches>(c.mode, useCallback(() => c.api.parts(id, { state, offset: from, limit: PARTS }), [c.api, id, state, from]));
  usePoll(s.poll, c.every, isOpen(j));
  const total = s.state.data?.total ?? (state ? j.parts[state] ?? 0 : j.parts_total);
  return (
    <div className="stack" style={{ gap: "0.5rem" }} data-testid="work-parts-list">
      <FilterRow count={plural(total, "part", "parts")}>
        <FilterSelect label="State of the parts" value={state} onChange={(v) => { setState(v); setFrom(0); }} testId="parts-state" options={[{ value: "", label: "Every part" }, ...["running", "waiting", "failed", "done", "cancelled"].map((x) => ({ value: x, label: `${partState(x)[0]} (${j.parts[x] ?? 0})` }))]} />
      </FilterRow>
      <SectionGate state={s.state} retry={s.retry} what="The parts" testId="parts-gate">
        {(d) => (
          <DataTable<CiBatch> caption="Parts of this work" rows={d.batches} rowKey={(b) => b.batch_id} testId="parts" none={<Muted>No part is in this state.</Muted>} columns={[
            { id: "what", head: "Part", cell: (b) => `${stepText(b.step)}${b.step === "read" ? `: ${dateText(b.window_start)} to ${lastDay(b.window_end)}` : ""}` }, { id: "src", head: "Source", cell: (b) => b.source },
            { id: "state", head: "State", cell: (b) => { const [w, t] = partState(b.state); return <><StateTag state={t}>{w}</StateTag>{b.error_code ? <div className="small">{whyText(b.error_code)}{b.next_try_at && b.state === "waiting" ? ` Next try after ${formatUtc(b.next_try_at)}.` : ""}</div> : null}</>; } },
            { id: "n", head: "Counted", cell: (b) => counted(b.counts) }, { id: "tries", head: "Tries", num: true, wide: true, cell: (b) => b.attempts },
          ]} />
        )}
      </SectionGate>
      {total > PARTS ? <Pager total={total} limit={PARTS} offset={from} onChange={setFrom} /> : null}
    </div>
  );
}

export function Progress({ c }: { c: Ctx }) {
  const w = useWork(c);
  return (
    <SectionGate state={w.state} retry={w.retry} what="The work" testId="progress-state">
      {(d) => {
        const now = d.jobs.filter(isOpen), past = d.jobs.filter((j) => !isOpen(j));
        return (
          <>
            <Outcome a={w.a} testId="work" />
            <Section title="Going on now" note={now.length ? `Looked at again every ${c.every / 1000} seconds while you see this page.` : undefined} testId="progress-now">
              {now.length ? <ul className="co-line">{now.map((j) => <Work key={j.job_id} j={j} may={d.may_change} c={c} a={w.a} open={now.length === 1} />)}</ul> : <div className="card-body"><EmptyState icon="activity" title="Nothing is being read now"><Link href={pathOf("backfill")}>Read the history</Link> or <Link href={pathOf("schedule")}>look for news</Link>.</EmptyState></div>}
            </Section>
            {past.length ? <Section title="Ended"><ul className="co-line">{past.map((j) => <Work key={j.job_id} j={j} may={d.may_change} c={c} a={w.a} />)}</ul></Section> : null}
          </>
        );
      }}
    </SectionGate>
  );
}

export function Coverage({ c }: { c: Ctx }) {
  const s = useSandbox<CiCoverage>(c.mode, useCallback(() => c.api.coverage(), [c.api]));
  if (!c.status.profile) return null;
  return (
    <SectionGate state={s.state} retry={s.retry} what="The coverage" testId="coverage-state">
      {(d) => {
        const t = d.totals, listed = d.sources.filter((x) => x.listed_all), known = listed.reduce((n, x) => n + x.found + x.read + x.failed, 0), read = listed.reduce((n, x) => n + x.read, 0);
        return (
          <>
            <div className="grid grid-kpi">
              <KpiCard icon="file" label="Pages read" value={t.read ?? 0} note={t.undated ? `${t.undated} of them name no day` : "every one names a day"} />
              <KpiCard icon="clock" label="Found, not read yet" value={t.found ?? 0} note="they belong to the range" />
              <KpiCard icon="alert" tone={t.failed ? "red" : ""} label="Could not be read" value={t.failed ?? 0} note={<Link href={`${pathOf("library")}?state=failed`}>See these pages</Link>} />
              <KpiCard icon="layers" label="Duplicates skipped" value={t.same ?? 0} note="the same text stood in another page" />
              <KpiCard icon="ban" label="Left out" value={(t.skipped ?? 0) + (t.outside ?? 0)} note={`${t.outside ?? 0} outside the range, ${t.skipped ?? 0} for another reason`} />
            </div>
            <Section title="What this covers" testId="coverage-meaning">
              <div className="card-body stack">
                <p style={{ margin: 0 }} data-testid="coverage-count">{known ? <><strong>{read.toLocaleString("en")} of {known.toLocaleString("en")} pages</strong> that {plural(listed.length, "approved source lists itself", "approved sources list themselves")} were read.</> : "No approved source has given a full list of its pages yet, so there is nothing to compare with."}{d.sources_not_listed ? ` ${plural(d.sources_not_listed, "source gives", "sources give")} no full list and ${d.sources_not_listed === 1 ? "is" : "are"} not in this number.` : ""}</p>
                <Muted>{d.meaning}</Muted>
                <Muted>Range: {dateText(d.range.from)} to {dateText(d.range.to)}. Last work that ended well: {at(d.last_finished_at)}.</Muted>
              </div>
            </Section>
            <Section title="Pages read, by the time they are from" testId="coverage-parts">
              <div className="card-body stack">
                {d.parts.some((p) => p.pages_read) ? <Bars label="Pages read for each part of the range" unit="pages" head="Part" data={d.parts.map((p) => ({ name: partName(p.from, d.range.part), value: p.pages_read }))} /> : <EmptyState title="No page with a day was read yet" />}
                <details><summary>Every part and its state</summary>
                  <DataTable caption="Parts of the range" rows={[...d.parts].reverse()} rowKey={(p) => p.from} none={null} testId="coverage-parts" columns={[
                    { id: "p", head: "Part", cell: (p) => partName(p.from, d.range.part) }, { id: "w", head: "Work", cell: (p) => { const [w, tone] = partState(p.work); return <StateTag state={tone}>{w}</StateTag>; } },
                    { id: "n", head: "Pages", num: true, cell: (p) => p.pages_read }, { id: "s", head: "Statements", num: true, cell: (p) => p.statements }, { id: "note", head: "Note", cell: (p) => (p.note ? sentence(p.note) : "none") },
                  ]} />
                </details>
              </div>
            </Section>
            <Section title="Each source" testId="coverage-sources">
              <DataTable caption="Pages of each source" rows={d.sources} rowKey={(x) => x.source_id} testId="coverage-source" none={<EmptyState title="No source is approved yet" />} columns={[
                { id: "s", head: "Source", cell: (x) => <Link href={`${pathOf("library")}?source=${x.source_id}`}>{x.name}</Link> },
                { id: "r", head: "Read", num: true, cell: (x) => (x.listed_all ? `${x.read} of ${x.found + x.read + x.failed}` : `${x.read}, full list not known`) }, { id: "f", head: "Failed", num: true, cell: (x) => x.failed },
                { id: "d", head: "Days", cell: (x) => (x.first_day ? `${dateText(x.first_day)} to ${dateText(x.last_day)}` : "not reported") }, { id: "l", head: "Last read", cell: (x) => at(x.last_read_at) },
                { id: "e", head: "Trouble", cell: (x) => (x.last_error ? `${whyText(x.last_error)}${x.open_again_at ? ` Asked again after ${formatUtc(x.open_again_at)}.` : ""}` : "none") },
              ]} />
            </Section>
          </>
        );
      }}
    </SectionGate>
  );
}

export function Freshness({ c }: { c: Ctx }) {
  const [from, setFrom] = useState(0);
  const s = useSandbox<CiFacts>(c.mode, useCallback(() => c.api.facts({ stale: true, state: "approved", offset: from }), [c.api, from]));
  const src = useSandbox<CiSources>(c.mode, useCallback(() => c.api.sources({ state: "approved", limit: 200 }), [c.api]));
  const a = useDo(s.refresh, c.refresh);
  const x = c.status, may = s.state.data?.may_change;
  return (
    <>
      <Section title="Health" testId="health">
        <div className="card-body stack">
          <dl className="kv">
            <Kv label="Collection" value={x.collecting ? "switched on" : "switched off on this installation"} /><Kv label="Way to websites" value={x.way_out.open ? "approved" : "not approved here yet"} /><Kv label="Search service" value={x.search.connected ? "connected" : "not connected"} />
            <Kv label="Last page read" value={x.last_read_at ? formatUtc(x.last_read_at) : null} /><Kv label="Last look for news" value={x.last_look_at ? formatUtc(x.last_look_at) : null} /><Kv label="Next look" value={x.next_look_at ? formatUtc(x.next_look_at) : "none is planned"} />
            <Kv label="Sources left alone for a while" value={x.sources_waiting} /><Kv label="Statements out of date" value={x.out_of_date} testId="health-stale" />
          </dl>
          {may ? <div><button type="button" className="btn" disabled={a.busy || !x.sources.approved} onClick={() => void a.go(async () => { const j = await c.api.start({ kind: "reread" }); return `Known pages are read again, in ${plural(j.parts_total, "part", "parts")}. A page that says something else puts its statements out of date.`; })} data-testid="reread">Read known pages again</button></div> : null}
          <Outcome a={a} testId="reread" />
        </div>
      </Section>
      <Section title="Out of date" note="They are not used any more. Their page changed, or their time has passed." testId="stale">
        <SectionGate state={s.state} retry={s.retry} what="The statements" testId="stale-state">
          {(d) => d.facts.length ? (
            <>{d.facts.map((f) => <article key={f.fact_id} className="co-item is-plain"><Statement f={f}><Muted>{f.stale_since ? `Out of date since ${formatUtc(f.stale_since)}.` : `It was good until ${at(f.good_until)}.`}</Muted></Statement></article>)}
              {d.total > d.facts.length ? <div className="card-body"><Pager total={d.total} limit={PAGE} offset={from} onChange={setFrom} /></div> : null}</>
          ) : <div className="card-body"><EmptyState icon="check" title="No approved statement is out of date" /></div>}
        </SectionGate>
      </Section>
      <Section title="When each source was read">
        <SectionGate state={src.state} retry={src.retry} what="The sources" testId="fresh-sources">
          {(d) => <DataTable caption="Last reading of each approved source" rows={[...d.sources].sort((p, q) => (p.last_read_at ?? "").localeCompare(q.last_read_at ?? ""))} rowKey={(r) => r.source_id} testId="fresh-source" none={<EmptyState title="No source is approved yet" />} columns={[
            { id: "n", head: "Source", cell: (r) => r.name }, { id: "l", head: "Last read", cell: (r) => at(r.last_read_at) }, { id: "f", head: "Failed in a row", num: true, cell: (r) => r.failures }, { id: "e", head: "Trouble", cell: (r) => (r.last_error ? whyText(r.last_error) : "none") },
          ]} />}
        </SectionGate>
      </Section>
    </>
  );
}
