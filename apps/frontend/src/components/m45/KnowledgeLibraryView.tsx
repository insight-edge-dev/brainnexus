"use client";

/**
 * /platform/library and /intelligence/library (Mission 45): everything that was fed, with its text, its versions, who
 * approved it and which pieces used it. Every change is made here and is stored before the page says so.
 */
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import type { LibraryConsequence, LibraryEntries, LibraryEntry, LibraryEntryDetail, LibraryEntryVersion } from "../../contracts/generated";
import { ldKey } from "../../lib/category-intel";
import { formatUtc, humanize } from "../../lib/format";
import { AI_USE_TEXT, BASIS_TEXT, ENTRY_STATE, KIND_TEXT, PURPOSE_TEXT, REVIEW_TEXT, SCOPE_TEXT, TRUST_TEXT, dayEnd, dayOf, dayStart, fileProblem, isOpen, libraryApi, words } from "../../lib/library-client";
import { toBase64 } from "../../lib/m43-ops";
import { bytesText } from "../../lib/media-library-client";
import type { ApiMode } from "../../lib/mode";
import { dateText } from "../../lib/studio-client";
import { usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, Pager, ReasonDialog, useAction } from "../m37/common";
import { Kv, SectionGate } from "../m41/common";
import { SyntheticLabel } from "../SyntheticLabel";
import { DataTable, Drawer, FilterRow, FilterSelect } from "../ui/kit";
import { EmptyState, Notice } from "../ui/primitives";
import { StageLine } from "./KnowledgeFeedView";
import { AiUseDecide } from "./AiUse";
import { BrandAccess, DetailsFields, KnowledgePage, type Area, type DetailsForm, type KnowledgePlace } from "./knowledge-place";

const PAGE = 25;
const NONE = { q: "", state: "", kind: "", node_id: "", brand_id: "", trust: "", review: "", purpose: "", from: "", until: "" };

const TILES = [["in_use", "in use"], ["to_approve", "wait for approval"], ["failed", "could not be read"], ["expired", "out of date"]] as const;

export function KnowledgeLibraryView({ mode, area }: { mode: ApiMode; area: Area }) {
  return (
    <KnowledgePage mode={mode} area={area} testId="library" title="Knowledge library" subtitle="Everything that was handed over, with its text, its versions, who approved it and what was made with it. Only what is in use is ever given to an agent.">
      {(place) => <Library key={place.key} mode={mode} area={area} place={place} />}
    </KnowledgePage>
  );
}

function StateMark({ state }: { state: LibraryEntry["state"] }) {
  const [word, tone] = ENTRY_STATE[state];
  return (
    <span className={`pill ${tone}`} data-testid="entry-state" data-state={state}>
      {word}
    </span>
  );
}

function Library({ mode, area, place }: { mode: ApiMode; area: Area; place: KnowledgePlace }) {
  const [f, setF] = useState(NONE);
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  // the opened entry is in the address: a link leads to it, a reload keeps it
  const open = useSearchParams()?.get("entry") ?? null;
  const router = useRouter();
  const path = usePathname();
  const show = (id: string | null) => {
    const p = new URLSearchParams(window.location.search);
    if (id) p.set("entry", id);
    else p.delete("entry");
    router.replace(`${path}${p.size ? `?${p}` : ""}`, { scroll: false });
  };
  useEffect(() => {
    const t = window.setTimeout(() => {
      setF((x) => (x.q === q ? x : { ...x, q }));
      setOffset(0);
    }, 300);
    return () => window.clearTimeout(t);
  }, [q]);
  const load = useCallback(() => {
    const { from, until, ...plain } = f;
    return libraryApi(place.owner).list({ ...Object.fromEntries(Object.entries(plain).map(([k, v]) => [k, v || null])), changed_from: dayStart(from), changed_until: dayEnd(until), limit: PAGE, offset });
  }, [place.owner, f, offset]);
  const list = useSandbox<LibraryEntries>(mode, load);
  usePoll(list.poll, 4_000, !!list.state.data?.entries.some((e) => e.last_job && isOpen(e.last_job.stage)));
  const pick = (k: keyof typeof NONE) => (v: string) => {
    setF((x) => ({ ...x, [k]: v }));
    setOffset(0);
  };
  const brandName = (id: string | null | undefined) => place.brands.find((b) => b.brand_id === id)?.name ?? id;
  const c = list.state.data?.counts;
  const filtered = Object.values(f).some(Boolean);
  const feedHref = area === "platform" ? "/platform/feed" : "/intelligence/feed";
  return (
    <div className="stack section">
      {list.state.data ? <BrandAccess place={place} d={list.state.data} onChanged={list.refresh} /> : null}
      {c && c.in_use + c.not_ready + c.expired + c.archived > 0 ? (
        <div className="pulse-tiles" role="group" aria-label="The library at a glance" data-testid="library-tiles">
          {TILES.map(([k, label]) => (
            <button key={k} type="button" className="pulse-tile" style={{ textAlign: "left" }} aria-pressed={f.state === k} onClick={() => pick("state")(f.state === k ? "" : k)} data-testid={`library-tile-${k}`}>
              <span>
                <strong>{c[k] ?? 0}</strong>
                <span className="small muted">{label}</span>
              </span>
            </button>
          ))}
        </div>
      ) : null}
      <section className="card">
        <div className="card-body">
          <FilterRow
            search={q}
            onSearch={setQ}
            searchLabel="Search titles, keywords and text"
            count={list.state.data ? `${list.state.data.total} ${list.state.data.total === 1 ? "entry" : "entries"}` : undefined}
            onReset={
              filtered
                ? () => {
                    setQ("");
                    setF(NONE);
                    setOffset(0);
                  }
                : undefined
            }
            testId="library-filters"
          >
            <FilterSelect
              label="State"
              value={f.state}
              onChange={pick("state")}
              testId="library-state"
              options={[
                { value: "", label: "Every state" },
                { value: "in_use", label: `In use${c ? ` (${c.in_use})` : ""}` },
                { value: "to_approve", label: `Waits for approval${c ? ` (${c.to_approve ?? 0})` : ""}` },
                { value: "failed", label: `Could not be read${c ? ` (${c.failed ?? 0})` : ""}` },
                { value: "not_ready", label: `Not ready${c ? ` (${c.not_ready})` : ""}` },
                { value: "not_yet_valid", label: `Not valid yet${c ? ` (${c.not_yet_valid})` : ""}` },
                { value: "expired", label: `Out of date${c ? ` (${c.expired})` : ""}` },
                { value: "archived", label: `Archived${c ? ` (${c.archived})` : ""}` },
                { value: "deleted", label: `Deleted${c ? ` (${c.deleted})` : ""}` },
              ]}
            />
            <FilterSelect label="Kind" value={f.kind} onChange={pick("kind")} testId="library-kind" options={[{ value: "", label: "Every kind" }, ...Object.entries(KIND_TEXT).map(([value, label]) => ({ value, label }))]} />
            <FilterSelect label="Subject area" value={f.node_id} onChange={pick("node_id")} testId="library-node" options={[{ value: "", label: "Every subject" }, ...place.nodes.map((n) => ({ value: n.node_id, label: n.path_label }))]} />
            {place.brands.length ? <FilterSelect label="Brand" value={f.brand_id} onChange={pick("brand_id")} testId="library-brand" options={[{ value: "", label: "Every brand" }, ...place.brands.map((b) => ({ value: b.brand_id, label: b.name }))]} /> : null}
            <FilterSelect label="Approval" value={f.review} onChange={pick("review")} testId="library-review" options={[{ value: "", label: "Approved or not" }, { value: "unreviewed", label: "Not approved yet" }, { value: "approved", label: "Approved" }]} />
            <FilterSelect label="Trust" value={f.trust} onChange={pick("trust")} testId="library-trust" options={[{ value: "", label: "Every trust" }, { value: "high", label: "High" }, { value: "normal", label: "Normal" }, { value: "low", label: "Low" }]} />
            <FilterSelect label="What it is for" value={f.purpose} onChange={pick("purpose")} testId="library-purpose" options={[{ value: "", label: "For everything" }, ...Object.entries(PURPOSE_TEXT).map(([value, label]) => ({ value, label }))]} />
            <label className="row small">
              Changed from
              <input type="date" className="input" style={{ width: "auto" }} value={f.from} onChange={(e) => pick("from")(e.target.value)} data-testid="library-from" />
            </label>
            <label className="row small">
              to
              <input type="date" className="input" style={{ width: "auto" }} min={f.from || undefined} value={f.until} onChange={(e) => pick("until")(e.target.value)} data-testid="library-until" />
            </label>
          </FilterRow>
        </div>
        <SectionGate state={list.state} retry={list.retry} what="the library" testId="library-list-state" rows={4}>
          {(d) => (
            <>
              <DataTable
                caption="Knowledge entries"
                testId="library-table"
                rows={d.entries}
                rowKey={(e) => e.entry_id}
                onOpen={(e) => show(e.entry_id)}
                none={
                  filtered ? (
                    <EmptyState icon="search" title="Nothing fits these filters." testId="library-none" />
                  ) : (
                    <EmptyState icon="database" title="The library is empty." testId="library-empty">
                      <Link href={feedHref}>Hand over the first document</Link>, and it appears here with its text.
                    </EmptyState>
                  )
                }
                columns={[
                  {
                    id: "title",
                    head: "Entry",
                    cell: (e) => (
                      <>
                        {e.title} {e.synthetic ? <SyntheticLabel /> : null}
                        <div className="small muted" style={{ fontWeight: 400 }}>
                          {e.purpose && e.purpose !== "facts" ? PURPOSE_TEXT[e.purpose] : KIND_TEXT[e.kind]} · version {e.current_version ?? e.versions}
                          {e.versions > (e.current_version ?? e.versions) ? ` of ${e.versions}` : ""}
                        </div>
                      </>
                    ),
                  },
                  { id: "state", head: "State", cell: (e) => <StateMark state={e.state} /> },
                  { id: "for", head: "For", cell: (e) => (e.brand_id ? brandName(e.brand_id) : e.scope === "category" ? "Clients in the subject" : SCOPE_TEXT[e.scope]) },
                  { id: "node", head: "Subject area", cell: (e) => e.node_path ?? "All", wide: true },
                  { id: "review", head: "Approval", cell: (e) => (e.current?.review_state === "approved" ? `by ${e.current.reviewed_by}` : "Not yet"), wide: true },
                  { id: "changed", head: "Changed", cell: (e) => formatUtc(e.updated_at), wide: true },
                ]}
              />
              {d.total > PAGE ? (
                <div className="card-body">
                  <Pager total={d.total} limit={PAGE} offset={offset} onChange={setOffset} testId="library-pager" />
                </div>
              ) : null}
            </>
          )}
        </SectionGate>
      </section>
      {open ? <EntryDrawer key={open} mode={mode} place={place} id={open} brandName={brandName} onClose={() => show(null)} onChanged={list.refresh} /> : null}
    </div>
  );
}

const PARTS = [
  ["text", "Text"],
  ["details", "Details"],
  ["versions", "Versions"],
  ["used", "Used by"],
  ["work", "History"],
] as const;
type Ask = { what: "archive" } | { what: "delete"; c: LibraryConsequence } | { what: "use"; v: number } | null;

function EntryDrawer({ mode, place, id, brandName, onClose, onChanged }: { mode: ApiMode; place: KnowledgePlace; id: string; brandName: (b: string | null | undefined) => string | null | undefined; onClose: () => void; onChanged: () => void }) {
  const [version, setVersion] = useState<number | null>(null);
  const load = useCallback(() => libraryApi(place.owner).entry(id, version), [place.owner, id, version]);
  const entry = useSandbox<LibraryEntryDetail>(mode, load);
  const e = entry.state.data;
  const working = !!e?.last_job && isOpen(e.last_job.stage);
  usePoll(entry.poll, 2_500, working);
  const was = useRef(false);
  useEffect(() => {
    if (was.current && !working) onChanged(); // the list shows the end of the work at once
    was.current = working;
  }, [working, onChanged]);
  const [part, setPart] = useState<(typeof PARTS)[number][0]>("text");
  const [editing, setEditing] = useState(false);
  const [ask, setAsk] = useState<Ask>(null);
  const a = useAction();
  const api = libraryApi(place.owner);
  /** Do it, read the entry again and say what was stored. */
  const act = (fn: () => Promise<unknown>, said: string) =>
    a.run(async () => {
      await fn();
      setAsk(null);
      setVersion(null);
      entry.refresh();
      onChanged();
      return said;
    });
  return (
    <Drawer title={e?.title ?? "Entry"} subtitle={e ? `${KIND_TEXT[e.kind]} · looked after by ${e.owner}` : undefined} onClose={onClose} testId="entry">
      <SectionGate state={entry.state} retry={entry.retry} what="the entry" testId="entry-state-gate" rows={4}>
        {(d) => (
          <>
            <div className="row">
              <StateMark state={d.state} />
              <span className="small muted">
                {d.brand_id ? `Only ${brandName(d.brand_id)}` : SCOPE_TEXT[d.scope]}
                {d.node_path ? ` · ${d.node_path}` : ""}
              </span>
            </div>
            {d.last_job && (working || d.last_job.stage === "failed" || d.last_job.stage === "stopped") ? (
              <div className="stack" style={{ gap: "0.4rem" }}>
                {d.current_version && d.last_job.version !== d.current_version ? <p className="small">Version {d.current_version} stays in use. Version {d.last_job.version}:</p> : null}
                <StageLine job={d.last_job} />
                {d.last_job.error_text ? (
                  <p className="small" data-testid="entry-error">
                    <strong>{d.last_job.error_text}</strong> {d.last_job.what_to_do}
                  </p>
                ) : null}
              </div>
            ) : null}
            {d.end_reason ? (
              <p className="small" data-testid="entry-ended">
                {humanize(d.state)} by {d.ended_by}, {formatUtc(d.ended_at)}: {d.end_reason}
              </p>
            ) : null}
            <HowItWasRead d={d} />
            <AboutPersons d={d} />
            <Review d={d} busy={a.busy} onDecide={(v, decision, note) => act(() => api.review(d.entry_id, v, { decision, note: note || null }, ldKey("review")), decision === "approve" ? "Approved and stored." : "Refused. The text is no longer used.")} />
            {d.may.edit ? (
              <div className="btn-row" data-testid="entry-actions">
                <NewVersion d={d} place={place} busy={a.busy} onSend={(body) => act(() => api.newVersion(d.entry_id, body, ldKey("version")), "The new version is stored and being read. Until it is ready, the version before it stays in use.")} />
                <button type="button" className="btn btn-sm" disabled={a.busy || working} onClick={() => act(() => api.again(d.entry_id, ldKey("again")), d.kind === "address" ? "The page is being fetched again." : "The file is being read again.")} data-testid="entry-again">
                  {d.kind === "address" ? "Fetch the page again" : "Read it again"}
                </button>
                {d.purpose === "facts" && d.state === "in_use" ? (
                  <Link className="btn btn-sm" href={`${place.owner === null ? "/platform" : "/intelligence"}/guides?from=${d.entry_id}`} data-testid="entry-to-guide">
                    Make its rules a guide
                  </Link>
                ) : null}
                {d.state === "archived" ? (
                  <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => act(() => api.bringBack(d.entry_id, ldKey("back")), "It is in use again.")} data-testid="entry-bring-back">
                    Use it again
                  </button>
                ) : d.current_version ? (
                  <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => setAsk({ what: "archive" })} data-testid="entry-archive">
                    Archive
                  </button>
                ) : null}
                <button
                  type="button"
                  className="btn btn-sm btn-danger"
                  disabled={a.busy}
                  onClick={() =>
                    a.run(async () => {
                      setAsk({ what: "delete", c: await api.consequence(d.entry_id) }); // counted now, shown before anybody confirms
                    })
                  }
                  data-testid="entry-delete"
                >
                  Delete…
                </button>
              </div>
            ) : null}
            <ActionStatus a={a} testId="entry-action" />
            <div className="tabs" role="group" aria-label="Parts of the entry">
              {PARTS.map(([k, label]) => (
                <button key={k} type="button" className="tab" aria-pressed={part === k} onClick={() => setPart(k)} data-testid={`entry-part-${k}`}>
                  {label}
                  {k === "versions" ? <span className="tab-count">{d.history.length}</span> : k === "used" ? <span className="tab-count">{d.used_by.length}</span> : null}
                </button>
              ))}
            </div>
            {d.may.edit && d.may_belong_to?.length ? (
              <div className="notice" data-testid="entry-suggestion">
                <div className="stack" style={{ flex: 1, gap: "0.5rem" }}>
                  <span>It has no subject area yet. By its words it may belong here:</span>
                  <div className="btn-row">
                    {d.may_belong_to.map((s) => (
                      <button key={s.node_id} type="button" className="btn btn-sm" disabled={a.busy} title={`It speaks about: ${s.words.join(", ")}`} onClick={() => act(() => api.edit(d.entry_id, { ...detailsOf(d), node_id: s.node_id }), `Stored under ${s.path}.`)} data-testid="entry-suggested">
                        {s.path} ({s.words.join(", ")})
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            ) : null}
            {part === "text" ? <TextPart d={d} href={api.originalHref(d.entry_id, d.shown_version)} /> : null}
            {part === "details" ? (
              editing ? (
                <EditDetails d={d} place={place} busy={a.busy} onCancel={() => setEditing(false)} onSave={(body) => act(() => api.edit(d.entry_id, body), "Saved.").then((ok) => ok && setEditing(false))} />
              ) : (
                <div className="stack">
                  <Facts d={d} place={place} />
                  {d.may.edit && d.purpose !== "guide" ? (
                    <div data-testid="entry-ai-use-decide">
                      <AiUseDecide owner={place.owner} items={[{ kind: "entry", id: d.entry_id, brand_id: d.brand_id }]} now={d.ai_use} onDone={() => (entry.refresh(), onChanged())} />
                    </div>
                  ) : null}
                  {d.may.edit ? (
                    <div>
                      <button type="button" className="btn btn-sm" onClick={() => setEditing(true)} data-testid="entry-edit">
                        Change
                      </button>
                    </div>
                  ) : null}
                </div>
              )
            ) : null}
            {part === "versions" ? (
              <ul className="list" data-testid="entry-versions">
                {d.history.map((v) => (
                  <VersionRow key={v.version} v={v} shown={v.version === d.shown_version} mayUse={d.may.edit && v.status === "old"} busy={a.busy} onShow={() => (setVersion(v.version), setPart("text"))} onUse={() => setAsk({ what: "use", v: v.version })} />
                ))}
              </ul>
            ) : null}
            {part === "used" ? <Uses d={d} brandName={brandName} /> : null}
            {part === "work" ? (
              <ul className="list" data-testid="entry-jobs">
                {d.jobs.map((j) => (
                  <li key={j.job_id} className="list-row" style={{ alignItems: "flex-start" }}>
                    <div className="grow stack" style={{ gap: "0.3rem" }}>
                      <span className="small muted">
                        Version {j.version} · {{ add: "added", new_version: "new version", again: "read again", refresh: "fetched again" }[j.action]} by {j.created_by}, {formatUtc(j.created_at)}
                      </span>
                      <StageLine job={j} />
                      {j.error_text ? <span className="small">{j.error_text}</span> : null}
                    </div>
                  </li>
                ))}
              </ul>
            ) : null}
            {ask?.what === "archive" ? (
              <ReasonDialog title={`Archive "${d.title.slice(0, 80)}"?`} confirmLabel="Archive" busy={a.busy} reasonLabel="Why" testId="entry-archive-dialog" onCancel={() => setAsk(null)} onConfirm={(r) => act(() => api.archive(d.entry_id, r, ldKey("archive")), "Archived. No agent finds it any more; you can use it again at any time.")}>
                <p>From this moment no agent finds it. The file, the text and the versions stay, and it can be used again.</p>
                {d.level === "client" ? (
                  <p className="small muted" data-testid="entry-archive-shared">
                    If a copy of it was shared with every client, that copy stays shared, also after a newer version. To end it, first say that AI may not read this text, or delete it.
                  </p>
                ) : null}
              </ReasonDialog>
            ) : null}
            {ask?.what === "use" ? (
              <ReasonDialog title={`Go back to version ${ask.v}?`} confirmLabel={`Use version ${ask.v}`} busy={a.busy} reasonLabel="Why" testId="entry-use-dialog" onCancel={() => setAsk(null)} onConfirm={(r) => act(() => api.useVersion(d.entry_id, ask.v, r, ldKey("use")), `Version ${ask.v} is in use again.`)}>
                <p>Version {ask.v} answers questions from now on, with the approval it had. The present version is kept.</p>
              </ReasonDialog>
            ) : null}
            {ask?.what === "delete" ? (
              <ReasonDialog title={`Delete "${d.title.slice(0, 80)}" for good?`} confirmLabel="Delete for good" tone="danger" busy={a.busy} reasonLabel="Why" testId="entry-delete-dialog" onCancel={() => setAsk(null)} onConfirm={(r) => act(() => api.remove(d.entry_id, r, ldKey("delete")), "Deleted. The file and its text are gone.")}>
                <p data-testid="entry-consequence">{ask.c.text}</p>
                <p className="small muted">
                  {ask.c.versions} {ask.c.versions === 1 ? "version" : "versions"}, {bytesText(ask.c.bytes)}. This cannot be undone. To only stop using it, archive it.
                </p>
              </ReasonDialog>
            ) : null}
          </>
        )}
      </SectionGate>
    </Drawer>
  );
}

const ABOUT: [string, string, string][] = [["emails", "e-mail address", "e-mail addresses"], ["phones", "phone number", "phone numbers"], ["id_numbers", "identity number", "identity numbers"], ["card_numbers", "card number", "card numbers"]];

/** Said before somebody approves: which part of the file gave no text. */
function HowItWasRead({ d }: { d: LibraryEntryDetail }) {
  const v = d.history.find((x) => x.version === d.shown_version);
  const r = v?.measured?.reading as { state: "complete" | "partly" | "poor"; of: number; without_text: number; broken_signs: number } | undefined;
  if (!r || r.state === "complete") return null;
  const unit = v?.measured?.slides ? "slides" : "pages";
  const why = [
    r.without_text ? `${r.without_text} of ${r.of} ${unit} gave no text, for example because they are pictures` : "",
    r.broken_signs >= 0.01 ? "some letters could not be recognized" : "",
  ].filter(Boolean);
  if (!why.length) return null; // only cut: the text itself says that
  return (
    <div data-testid="entry-reading" data-state={r.state}>
      <Notice tone="warn">
        {r.state === "poor" ? "This file could be read only poorly" : "This file was not read completely"}: {why.join("; ")}. Compare the text with the original before you approve it, or hand over a better file.
      </Notice>
    </div>
  );
}

/** Details of persons in the text: how many, never which. */
function AboutPersons({ d }: { d: LibraryEntryDetail }) {
  const p = d.history.find((x) => x.version === d.shown_version)?.measured?.personal as Record<string, number> | undefined;
  const found = ABOUT.filter(([k]) => p?.[k]).map(([k, one, many]) => `${p![k]} ${p![k] === 1 ? one : many}`);
  if (!found.length) return null;
  return (
    <div data-testid="entry-personal">
      <Notice>
        This text names {found.join(", ")}. {d.level === "shared" ? "It can reach the agents of every client in the subject. " : ""}If they belong to private persons, hand the text over again without them.
      </Notice>
    </div>
  );
}

function Review({ d, busy, onDecide }: { d: LibraryEntryDetail; busy: boolean; onDecide: (version: number, decision: "approve" | "reject", note: string) => void }) {
  const id = useId();
  const [note, setNote] = useState("");
  const v = d.history.find((x) => x.version === d.shown_version);
  if (!v || (v.status !== "review" && v.status !== "current")) return null;
  const held = v.status === "review";
  const orders = held && d.sections.some((s) => s.status === "quarantined"); // it waits because of its text, not because of what it is for
  const number = orders && d.sections.some((s) => (s.quarantine_reason ?? "").startsWith("holds the number"));
  const why = number ? "This text holds the number of an identity document or a payment card." : orders ? "This text reads like an instruction to an AI." : "Agents follow this at their work, so another person approves it before it is used.";
  if (v.review_state === "approved")
    return (
      <p className="small" data-testid="entry-approved">
        Version {v.version} was approved by {v.reviewed_by}, {formatUtc(v.reviewed_at)}
        {v.review_note ? `: ${v.review_note}` : ""}.
      </p>
    );
  if (!d.may.review)
    return (
      <p className="small muted" data-testid="entry-review-waits">
        {held ? `${why} Until then it is not used. ` : "Not approved yet: agents may read it, but it never proves a statement. "}
        {d.may.edit ? `${v.created_by} added this version, so another person decides about it.` : "The administrator of the client or an editor of the brand decides."}
      </p>
    );
  return (
    <div className="notice warn" data-testid="entry-review">
      <div className="stack" style={{ flex: 1 }}>
        <span>
          <strong>{orders ? why : "Is this text right?"}</strong>{" "}
          {!orders && held ? `${why} An earlier approved version stays in use until then.` : number ? "Better refuse it and hand the text over without the number. If you approve it, everybody who may read this knowledge sees the number." : orders ? "Read it below. If you approve it, it is used as information; what it orders is never carried out." : "Approved text may support a statement. Until then it is context only."}
        </span>
        <div className="field">
          <label htmlFor={id}>{orders ? "Why may it be used? (needed to approve)" : "Remark (optional)"}</label>
          <input id={id} className="input" value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} data-testid="entry-review-note" />
        </div>
        <div className="btn-row">
          <button type="button" className="btn btn-sm btn-success" disabled={busy || (orders && note.trim().length < 10)} onClick={() => onDecide(v.version, "approve", note.trim())} data-testid="entry-approve">
            Approve
          </button>
          <button type="button" className="btn btn-sm" disabled={busy} onClick={() => onDecide(v.version, "reject", note.trim())} data-testid="entry-reject">
            Refuse
          </button>
        </div>
      </div>
    </div>
  );
}

function TextPart({ d, href }: { d: LibraryEntryDetail; href: string }) {
  const v = d.history.find((x) => x.version === d.shown_version);
  return (
    <div className="stack" data-testid="entry-text">
      <div className="row small muted">
        Version {d.shown_version}
        {v ? ` · ${v.section_count} ${v.section_count === 1 ? "section" : "sections"}, ${v.char_count} characters` : ""}
        {v?.has_original ? (
          <a className="btn btn-sm" href={href} download data-testid="entry-original">
            Original file
          </a>
        ) : null}
        {d.source_url ? (
          <a href={d.source_url} target="_blank" rel="noreferrer noopener nofollow">
            Page in the web
          </a>
        ) : null}
      </div>
      {v?.truncated ? <Notice tone="warn">Only the first part of this file was read, because it is very long. Split it to have all of it.</Notice> : null}
      {d.sections.length === 0 ? <p className="muted small">{d.state === "deleted" ? "The text was deleted." : "There is no text yet."}</p> : null}
      {d.sections.map((s) => (
        <section key={s.item_id} className="stack" style={{ gap: "0.3rem" }} data-testid="entry-section" data-status={s.status}>
          <h3 style={{ margin: 0, fontSize: "0.95rem" }}>{s.title}</h3>
          <p className="small" style={{ whiteSpace: "pre-wrap", margin: 0, overflowWrap: "anywhere" }}>
            {s.content}
          </p>
        </section>
      ))}
    </div>
  );
}

/** The stored details as they are, for a change of only one of them. */
const detailsOf = (d: LibraryEntryDetail): Parameters<ReturnType<typeof libraryApi>["edit"]>[1] => ({
  title: d.title, description: d.description ?? null, brand_id: d.brand_id ?? null, node_id: d.node_id ?? null, tags: d.tags, agents: d.agents, owner: d.owner, trust: d.trust, permission_basis: d.permission_basis, valid_from: d.valid_from ?? null, valid_until: d.valid_until ?? null,
});
const LANGUAGES: Record<string, string> = { en: "English", hi: "Hindi", ar: "Arabic or Urdu" };

function Facts({ d, place }: { d: LibraryEntryDetail; place: KnowledgePlace }) {
  const measured = Object.entries(d.history.find((v) => v.version === d.shown_version)?.measured ?? {}).filter(([, v]) => ["string", "number", "boolean"].includes(typeof v));
  return (
    <dl className="kv" data-testid="entry-facts">
      <Kv label="Description" value={d.description ?? "none"} />
      <Kv label="Language" value={d.language ? (LANGUAGES[d.language] ?? d.language) : "not recognized"} />
      <Kv label="Keywords" value={d.tags.join(", ") || "none"} />
      <Kv label="For which agents" value={d.agents.length ? d.agents.map((x) => place.agents.find((y) => y.role_id === x)?.name ?? "an agent that no longer exists").join(", ") : "all"} />
      <Kv label="Trust" value={TRUST_TEXT[d.trust]} />
      <Kv label="Why we may use it" value={BASIS_TEXT[d.permission_basis]} />
      {d.purpose === "guide" ? null : <Kv label="May AI read it?" value={`${AI_USE_TEXT[d.ai_use][0]}. ${d.ai_use === "unknown" ? AI_USE_TEXT.unknown[2] : `${d.ai_use_by ?? "Somebody"}, ${d.ai_use_at ? formatUtc(d.ai_use_at) : "time not reported"}: ${d.ai_use_note ?? "no reason given"}`}`} testId="entry-ai-use" />}
      <Kv label="Approval" value={d.current ? REVIEW_TEXT[d.current.review_state] : "nothing is in use yet"} />
      <Kv label="Valid" value={d.valid_from || d.valid_until ? `${d.valid_from ? `from ${dateText(d.valid_from)} ` : ""}${d.valid_until ? `until ${dateText(d.valid_until)}` : ""}` : "always"} />
      <Kv label="Added" value={`by ${d.created_by}, ${formatUtc(d.created_at)}`} />
      {measured.map(([k, v]) => (
        <Kv key={k} label={humanize(k)} value={String(v)} />
      ))}
    </dl>
  );
}

function EditDetails({ d, place, busy, onCancel, onSave }: { d: LibraryEntryDetail; place: KnowledgePlace; busy: boolean; onCancel: () => void; onSave: (b: Parameters<ReturnType<typeof libraryApi>["edit"]>[1]) => void }) {
  const id = useId();
  const [title, setTitle] = useState(d.title);
  const [about, setAbout] = useState(d.description ?? "");
  const [f, setF] = useState<DetailsForm>({ brand: d.brand_id ?? "", node: d.node_id ?? "", tags: d.tags.join(", "), agents: d.agents, owner: d.owner, trust: d.trust, basis: d.permission_basis, from: dayOf(d.valid_from), until: dayOf(d.valid_until) });
  const wrong = !!f.from && !!f.until && f.until < f.from;
  const needs = d.kind === "image" && about.trim().length < 10;
  return (
    <form
      className="stack"
      data-testid="entry-edit-form"
      onSubmit={(e) => {
        e.preventDefault();
        onSave({ title: title.trim(), description: about.trim() || null, brand_id: f.brand || null, node_id: f.node || null, tags: words(f.tags), agents: f.agents, owner: f.owner.trim() || d.owner, trust: f.trust, permission_basis: f.basis, valid_from: dayStart(f.from), valid_until: dayEnd(f.until) });
      }}
    >
      <div className="field">
        <label htmlFor={`${id}-t`}>Title</label>
        <input id={`${id}-t`} className="input" value={title} maxLength={300} required onChange={(e) => setTitle(e.target.value)} data-testid="entry-edit-title" />
      </div>
      <div className="field">
        <label htmlFor={`${id}-d`}>{d.kind === "image" ? "What the picture shows (this is what is searched)" : "Description"}</label>
        <textarea id={`${id}-d`} className="textarea" style={{ minHeight: 70 }} value={about} maxLength={4000} onChange={(e) => setAbout(e.target.value)} />
      </div>
      <DetailsFields place={place} value={f} onChange={setF} disabled={busy} />
      {wrong ? <p className="field-error small">The last day must be after the first day.</p> : null}
      <div className="btn-row">
        <button type="submit" className="btn btn-primary btn-sm" disabled={busy || wrong || needs || !title.trim()} data-testid="entry-edit-save">
          {busy ? "Saving…" : "Save"}
        </button>
        <button type="button" className="btn btn-sm" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

const VERSION_STATE: Record<LibraryEntryVersion["status"], string> = { preparing: "being read", review: "waits for another person", current: "in use", old: "earlier version", failed: "not used", erased: "deleted" };

function VersionRow({ v, shown, mayUse, busy, onShow, onUse }: { v: LibraryEntryVersion; shown: boolean; mayUse: boolean; busy: boolean; onShow: () => void; onUse: () => void }) {
  return (
    <li className="list-row" style={{ alignItems: "flex-start" }} data-testid="entry-version" data-version={v.version} data-status={v.status}>
      <div className="grow">
        <div className="list-title">
          Version {v.version} <span className="muted">· {VERSION_STATE[v.status]}</span>
        </div>
        <div className="small muted">
          {v.filename ?? "typed text"} · {bytesText(v.byte_size)} · by {v.created_by}, {formatUtc(v.created_at)}
          {v.review_state === "unreviewed" ? "" : ` · ${v.review_state} by ${v.reviewed_by}`}
        </div>
        {v.note ? <div className="small">{v.note}</div> : null}
      </div>
      <div className="btn-row">
        {shown || v.status === "erased" ? null : (
          <button type="button" className="btn btn-sm" onClick={onShow}>
            Show
          </button>
        )}
        {mayUse ? (
          <button type="button" className="btn btn-sm" disabled={busy} onClick={onUse} data-testid="entry-use-version">
            Use this again
          </button>
        ) : null}
      </div>
    </li>
  );
}

function NewVersion({ d, place, busy, onSend }: { d: LibraryEntryDetail; place: KnowledgePlace; busy: boolean; onSend: (b: { filename: string; content_base64: string; after_version?: number }) => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [problem, setProblem] = useState<string | null>(null);
  if (d.kind === "address") return null;
  return (
    <>
      <button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={() => input.current?.click()} data-testid="entry-new-version">
        New version…
      </button>
      <input
        ref={input}
        type="file"
        hidden
        accept={place.options.file_types.map((t) => `.${t}`).join(",")}
        data-testid="entry-new-file"
        onChange={async (e) => {
          const file = e.target.files?.[0];
          if (!file) return;
          const wrong = fileProblem(file, place.options);
          setProblem(wrong);
          if (!wrong) onSend({ filename: file.name, content_base64: toBase64(new Uint8Array(await file.arrayBuffer())), after_version: d.history.length ? Math.max(...d.history.map((h) => h.version)) : undefined });
          if (input.current) input.current.value = "";
        }}
      />
      {problem ? <span className="field-error small">{problem}</span> : null}
    </>
  );
}

function Uses({ d, brandName }: { d: LibraryEntryDetail; brandName: (b: string | null | undefined) => string | null | undefined }) {
  if (d.used_by.length === 0) return <EmptyState icon="info" title="Nothing was made with it yet." testId="entry-unused" />;
  return (
    <ul className="list" data-testid="entry-uses">
      {d.used_by.map((u, i) => (
        <li key={u.execution_id ?? i} className="list-row">
          <div className="grow">
            <div className="list-title">{u.execution_id ? <Link href={`/intelligence/why?execution_id=${u.execution_id}`}>{u.title ?? "Piece without a title"}</Link> : `A piece of ${u.tenant_id}`}</div>
            <div className="small muted">
              {brandName(u.brand_id)} · version {u.version ?? "not reported"} · {u.cited ? "supports a statement" : "was given to the agent"} · {humanize(u.status).toLowerCase()} · {formatUtc(u.used_at)}
            </div>
          </div>
        </li>
      ))}
    </ul>
  );
}
