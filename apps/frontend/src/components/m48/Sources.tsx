"use client";

/** Source Discovery and Source Registry (Mission 48, PROPOSED ADR-0089). An address is read only after another person approved it, with its terms and the right it is read on. */
import Link from "next/link";
import { useCallback, useState } from "react";
import type { CiSourceIn, CiSourceRow, CiSources } from "../../contracts/generated";
import { CATEGORY, PAGE, SOURCE_KIND, categoryText, foundBy, pathOf, plural, robotsText, safeHref, sentence, sourceKindText, sourceState, whyText } from "../../lib/company-client";
import { BASIS_TEXT } from "../../lib/library-client";
import { useSandbox } from "../../lib/use-sandbox";
import { Pager, ReasonDialog } from "../m37/common";
import { SectionGate } from "../m41/common";
import { Choice, Text } from "../m47/parts";
import { SyntheticLabel } from "../SyntheticLabel";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { FilterRow, FilterSelect, StateTag } from "../ui/kit";
import { EmptyState, Notice } from "../ui/primitives";
import { Away, Facts, LooksOnly, Muted, Next, Outcome, Section, at, useDo, type Ctx } from "./parts";

const pairs = (o: Record<string, string>) => Object.entries(o) as [string, string][];
type Change = "pause" | "go_on" | "revoke";
type Asked = { s: CiSourceRow; what: "approve" | "refuse" | "ai" | Change };

function useSources(c: Ctx, q: Record<string, string | number | null>) {
  const { state, category, offset } = q;
  const s = useSandbox<CiSources>(c.mode, useCallback(() => c.api.sources({ state, category, offset, limit: PAGE }), [c.api, state, category, offset]));
  return { ...s, a: useDo(s.refresh, c.refresh) };
}

export function Discovery({ c }: { c: Ctx }) {
  const [offset, setOffset] = useState(0);
  const s = useSources(c, { state: "candidate", category: null, offset });
  const a = s.a, set = c.status.profile;
  return (
    <>
      {c.status.search.connected ? null : <Notice><span data-testid="search-off"><strong>No search service is connected.</strong> {sentence(c.status.search.why ?? "")} New addresses come from the profile, from people and from links on approved sites.</span></Notice>}
      <SectionGate state={s.state} retry={s.retry} what="The addresses" testId="discovery-state">
        {(d) => (
          <>
            {d.may_change ? (
              <>
                <Section title="Find addresses">
                  <div className="card-body stack">
                    <div className="btn-row">
                      <button type="button" className="btn" disabled={a.busy || !set} onClick={() => void a.go(async () => { const n = (await c.api.fromProfile()).source_ids.length; return n ? `${plural(n, "address was", "addresses were")} added from the profile.` : "The addresses of the profile are in the list already."; })} data-testid="from-profile">Take them from the profile</button>
                      <button type="button" className="btn" disabled={a.busy || !set || !d.counts.approved} title={d.counts.approved ? undefined : "First approve one source"} onClick={() => void a.go(async () => { const j = await c.api.start({ kind: "discovery" }); return `The search in approved sites has started with ${plural(j.parts_total, "part", "parts")}.`; })} data-testid="discover">Look in approved sites</button>
                    </div>
                    <Muted>Looking in approved sites reads their lists of pages and their links. What it finds waits below. Follow it under <Link href={pathOf("progress")}>Live Collection Progress</Link>.</Muted>
                    <Outcome a={a} testId="sources" />
                  </div>
                </Section>
                <Propose c={c} busy={a.busy} onSend={(b) => a.go(async () => { const r = await c.api.propose(b); return `${r.name} waits for approval by another person.`; })} />
              </>
            ) : <LooksOnly what="An editor of the brand or an administrator of the client can add and approve addresses." />}
            <Section title="Waiting for approval" note="The mark from 0 to 100 comes from fixed rules. It says how well an address fits the profile." testId="candidates">
              <List c={c} d={d} a={a} total={d.total} offset={offset} setOffset={setOffset} none="No address waits. Take some from the profile, or write one yourself." />
            </Section>
          </>
        )}
      </SectionGate>
    </>
  );
}

function Propose({ busy, onSend }: { c: Ctx; busy: boolean; onSend: (b: CiSourceIn) => Promise<boolean> }) {
  const start = { url: "", kind: "website", category: "", competitor: "", name: "", why: "", terms: "" };
  const [f, setF] = useState(start);
  const set = (k: keyof typeof start) => (v: string) => setF((x) => ({ ...x, [k]: v }));
  const short = f.category === "competitor" && !f.competitor.trim();
  return (
    <details className="card fold" data-testid="propose">
      <summary>Write an address yourself</summary>
      <form className="card-body stack" onSubmit={(e) => {
        e.preventDefault();
        void onSend({ url: f.url.trim(), kind: f.kind as CiSourceIn["kind"], category: (f.category || null) as CiSourceIn["category"], competitor: f.category === "competitor" ? f.competitor.trim() : null, name: f.name.trim() || null, why: f.why.trim() || null, terms_url: f.terms.trim() || null })
          .then((ok) => { if (ok) setF(start); });
      }}>
        <div className="form-grid">
          <Text label="Address" value={f.url} onChange={set("url")} max={2048} type="url" required hint="It starts with https://" testId="propose-url" />
          <Choice label="What it is" value={f.kind} options={pairs(SOURCE_KIND)} onChange={set("kind")} testId="propose-kind" />
          <Choice label="What it is about" value={f.category} options={[["", "Let the rules say it"], ...pairs(CATEGORY)]} onChange={set("category")} testId="propose-category" />
          {f.category === "competitor" ? <Text label="Which competitor" value={f.competitor} onChange={set("competitor")} max={120} required testId="propose-competitor" /> : null}
          <Text label="Name" value={f.name} onChange={set("name")} max={200} hint="If you leave it empty, the name of the site is used." testId="propose-name" />
          <Text label="Page with its terms" value={f.terms} onChange={set("terms")} max={2048} type="url" hint="The person who approves it needs it." testId="propose-terms" />
          <Text label="Why it is useful" value={f.why} onChange={set("why")} max={300} wide testId="propose-why" />
        </div>
        <div><button type="submit" className="btn btn-primary" disabled={busy || !f.url.trim() || short} data-testid="propose-send">Propose this address</button></div>
      </form>
    </details>
  );
}

export function Registry({ c }: { c: Ctx }) {
  const [state, setState] = useState("");
  const [category, setCategory] = useState("");
  const [offset, setOffset] = useState(0);
  const s = useSources(c, { state: state || null, category: category || null, offset });
  const all = s.state.data?.counts ?? c.status.sources;
  return (
    <Section title="All addresses" testId="registry" right={<Next c={c} href="/intelligence/sources">Sources of the whole client</Next>}>
      <FilterRow count={s.state.data ? plural(s.state.data.total, "address", "addresses") : undefined} onReset={state || category ? () => { setState(""); setCategory(""); setOffset(0); } : undefined}>
        <FilterSelect label="State" value={state} onChange={(v) => { setState(v); setOffset(0); }} testId="registry-filter-state" options={[{ value: "", label: "Every state" }, ...["candidate", "approved", "paused", "refused", "revoked"].map((x) => ({ value: x, label: `${sourceState(x)[0]} (${all[x] ?? 0})` }))]} />
        <FilterSelect label="About" value={category} onChange={(v) => { setCategory(v); setOffset(0); }} options={[{ value: "", label: "About anything" }, ...pairs(CATEGORY).map(([value, label]) => ({ value, label }))]} />
      </FilterRow>
      <SectionGate state={s.state} retry={s.retry} what="The addresses" testId="registry-state">
        {(d) => (
          <>
            <div className="card-body" style={{ paddingBlock: s.a.done || s.a.error ? undefined : 0 }}><Outcome a={s.a} testId="sources" /></div>
            <List c={c} d={d} a={s.a} total={d.total} offset={offset} setOffset={setOffset} none={state || category ? "Nothing fits these filters." : "No address is in the list yet. Go to Source Discovery first."} />
          </>
        )}
      </SectionGate>
    </Section>
  );
}

function List({ c, d, a, total, offset, setOffset, none }: { c: Ctx; d: CiSources; a: ReturnType<typeof useDo>; total: number; offset: number; setOffset: (n: number) => void; none: string }) {
  const [ask, setAsk] = useState<Asked | null>(null);
  const done = () => setAsk(null);
  const change = (s: CiSourceRow, what: Change, reason: string) => a.go(async () => { await c.api.changeSource(s.source_id, what, reason); return `${s.name}: ${{ pause: "paused", go_on: "is read again", revoke: "revoked. Its statements are out of use" }[what]}.`; }).then(done);
  if (!d.sources.length) return <div className="card-body"><EmptyState title={none} icon="globe" /></div>;
  return (
    <>
      <ul className="co-line" data-testid="source-list">
        {d.sources.map((s) => <Source key={s.source_id} s={s} may={d.may_change} busy={a.busy} onAsk={(what) => { a.reset(); setAsk({ s, what }); }} />)}
      </ul>
      {total > PAGE ? <div className="card-body"><Pager total={total} limit={PAGE} offset={offset} onChange={setOffset} /></div> : null}
      {ask?.what === "approve" ? <Approve s={ask.s} c={c} a={a} onClose={done} /> : null}
      {ask?.what === "ai" ? (
        <ReasonDialog title={ask.s.ai_use === "allowed" ? `May AI no longer read ${ask.s.name}?` : `May AI read ${ask.s.name}?`} confirmLabel={ask.s.ai_use === "allowed" ? "AI may not read it" : "AI may read it"} tone={ask.s.ai_use === "allowed" ? "danger" : "primary"} busy={a.busy} testId="source-ai-dialog" onCancel={done}
          onConfirm={(note) => void a.go(async () => { const answer = ask.s.ai_use === "allowed" ? "refused" as const : "allowed" as const; await c.api.sourceForAi(ask.s.source_id, answer, note); return `${ask.s.name}: AI ${answer === "allowed" ? "may read it now" : "may not read it any more"}.`; }).then(done)}>
          <p>{ask.s.ai_use === "allowed" ? "Answers and new content stop using its statements at once. People still see them." : "Answers and content may use its approved statements. Write what this rests on: a contract, the terms, or the word of the owner."}</p>
        </ReasonDialog>
      ) : null}
      {ask && ask.what !== "approve" && ask.what !== "ai" ? (
        <ReasonDialog title={`${{ refuse: "Refuse", pause: "Pause", go_on: "Go on with", revoke: "Revoke" }[ask.what]} ${ask.s.name}?`} confirmLabel={{ refuse: "Refuse it", pause: "Pause it", go_on: "Go on", revoke: "Revoke it for good" }[ask.what]} tone={ask.what === "refuse" || ask.what === "revoke" ? "danger" : "primary"} busy={a.busy} testId="source-dialog"
          onCancel={done} onConfirm={(reason) => void (ask.what === "refuse" ? a.go(async () => { await c.api.decideSource(ask.s.source_id, { decision: "refuse", note: reason }); return `${ask.s.name} is refused. It is not read.`; }).then(done) : change(ask.s, ask.what as Change, reason))}>
          <p>{{ refuse: "It is not read, and it stays in the list as refused.", pause: "Nothing new is read there. Its approved statements can still be used.", go_on: "The next work reads it again.", revoke: "This cannot be undone. Nothing is read there any more, and every statement from it is out of use at once." }[ask.what]}</p>
        </ReasonDialog>
      ) : null}
    </>
  );
}

function Source({ s, may, busy, onAsk }: { s: CiSourceRow; may: boolean; busy: boolean; onAsk: (what: Asked["what"]) => void }) {
  const [word, tone] = sourceState(s.state);
  const open = s.state === "approved" || s.state === "paused";
  return (
    <li className="stack" style={{ gap: "0.5rem", overflowWrap: "anywhere" }} data-testid="source" data-state={s.state} data-source={s.source_id}>
      <div className="row" style={{ gap: "0.5rem", flexWrap: "wrap" }}>
        <strong>{s.name}</strong> <StateTag state={tone}>{word}</StateTag> <span className="pill">{categoryText(s.category)}{s.competitor ? `: ${s.competitor}` : ""}</span> {s.synthetic ? <SyntheticLabel /> : null}
      </div>
      <div className="small"><Away url={s.url} /></div>
      <Facts items={[
        ["Type", sourceKindText(s.kind)], ["Found", foundBy(s.found_by)], ["Fits the profile", `${s.relevance} of 100`], ["Rules of the site", robotsText(s.robots ?? "unknown")],
        s.terms_url ? ["Terms", <Away key="t" url={s.terms_url}>terms page</Away>] : ["Terms", "not named yet"],
        open ? ["Right", s.permission_basis ? BASIS_TEXT[s.permission_basis as keyof typeof BASIS_TEXT] ?? s.permission_basis : null] : null,
        open ? ["AI may read it", s.ai_use === "allowed" ? "yes" : s.ai_use === "refused" ? "no" : "not decided, so no"] : null,
        open ? ["Pages", `${s.pages_read} read of ${s.pages_found} found, at most ${s.max_pages}`] : null, open ? ["Last read", at(s.last_read_at)] : null,
      ]} />
      {s.relevance_why.length || s.evidence ? (
        <details className="small"><summary>Why it is in the list</summary><p style={{ marginBlock: "0.4rem" }}>{sentence(s.evidence)}</p>{s.relevance_why.length ? <ul style={{ margin: 0 }}>{s.relevance_why.map((w) => <li key={w}>{w}</li>)}</ul> : null}{s.found_at_url ? <p style={{ marginBlock: "0.4rem" }}>Found at <Away url={s.found_at_url} /></p> : null}<p style={{ marginBlock: "0.4rem" }}>Proposed by {s.proposed_by}, {at(s.proposed_at)}.</p></details>
      ) : null}
      {s.last_error ? <Notice tone="warn">{whyText(s.last_error)}{s.open_again_at ? ` It is asked again after ${at(s.open_again_at)}.` : ""}</Notice> : null}
      {s.decided_by ? <Muted>Decided by {s.decided_by}, {at(s.decided_at)}{s.decision_note ? `: ${s.decision_note}` : ""}</Muted> : null}
      {may ? (
        <div className="btn-row">
          {s.may_decide ? <><button type="button" className="btn btn-sm btn-success" disabled={busy} onClick={() => onAsk("approve")} data-testid="source-approve">Approve…</button><button type="button" className="btn btn-sm" disabled={busy} onClick={() => onAsk("refuse")} data-testid="source-refuse">Refuse…</button></> : null}
          {s.state === "approved" ? <button type="button" className="btn btn-sm" disabled={busy} onClick={() => onAsk("pause")} data-testid="source-pause">Pause…</button> : null}
          {s.state === "paused" ? <button type="button" className="btn btn-sm" disabled={busy} onClick={() => onAsk("go_on")} data-testid="source-go-on">Go on…</button> : null}
          {open ? <button type="button" className="btn btn-sm" disabled={busy} onClick={() => onAsk("ai")} data-testid="source-ai">{s.ai_use === "allowed" ? "AI may not read it…" : "AI may read it…"}</button> : null}
          {open ? <button type="button" className="btn btn-sm btn-danger" disabled={busy} onClick={() => onAsk("revoke")} data-testid="source-revoke">Revoke…</button> : null}
          {s.pages_found ? <Link className="btn btn-sm" href={`${pathOf("library")}?source=${s.source_id}`}>Its pages</Link> : null}
        </div>
      ) : null}
      {may && s.state === "candidate" && !s.may_decide ? <Muted>You proposed it, so another person decides.</Muted> : null}
    </li>
  );
}

/** What the server asks for before an address is read: its terms, the right, and the answer for AI. */
function Approve({ s, c, a, onClose }: { s: CiSourceRow; c: Ctx; a: ReturnType<typeof useDo>; onClose: () => void }) {
  const [f, setF] = useState({ terms: s.terms_url ?? "", read: false, basis: "", ai: "", note: "", full: s.full_text, pages: String(s.max_pages), wait: String(s.min_delay_ms / 1000) });
  const set = (k: "terms" | "basis" | "ai" | "note" | "pages" | "wait") => (v: string) => setF((x) => ({ ...x, [k]: v }));
  const pages = Number(f.pages), wait = Math.round(Number(f.wait) * 1000);
  const ok = safeHref(f.terms) && f.read && f.basis && Number.isInteger(pages) && pages >= 1 && pages <= 100_000 && wait >= 0 && wait <= 60_000;
  const send = () => a.go(async () => {
    await c.api.decideSource(s.source_id, { decision: "approve", terms_url: f.terms.trim(), terms_read: true, permission_basis: f.basis, ai_use: (f.ai || null) as "allowed" | "refused" | null, note: f.note.trim() || null, full_text: f.full, max_pages: pages, min_delay_ms: wait });
    return `${s.name} is approved. The next work reads it.`;
  }).then((good) => { if (good) onClose(); });
  return (
    <ConfirmDialog title={`Approve ${s.name}?`} confirmLabel="Approve this source" confirmTone="success" busy={a.busy} confirmDisabled={!ok} onCancel={onClose} onConfirm={() => void send()} testId="approve-dialog">
      <div className="stack">
        <p style={{ margin: 0 }}><Away url={s.url} /></p>
        {c.status.about ? <details><summary>What the company does</summary><p style={{ whiteSpace: "pre-line", marginBottom: 0 }}>{c.status.about}</p></details> : null}
        <Text label="Page with the terms of this site" type="url" max={2048} value={f.terms} onChange={set("terms")} testId="approve-terms" />
        <label className="check-row"><input type="checkbox" checked={f.read} onChange={(e) => setF((x) => ({ ...x, read: e.target.checked }))} data-testid="approve-read" /> <span>I read the terms, and they allow it.</span></label>
        <Choice label="On which right is it read?" value={f.basis} options={[["", "Choose one"], ...pairs(BASIS_TEXT)]} onChange={set("basis")} testId="approve-basis" />
        <Choice label="May AI read what comes from here?" value={f.ai} options={[["", "Not decided, so no"], ["allowed", "Yes"], ["refused", "No"]]} onChange={set("ai")} testId="approve-ai" hint="Answers and content use its statements only with a yes." />
        <label className="check-row"><input type="checkbox" checked={f.full} onChange={(e) => setF((x) => ({ ...x, full: e.target.checked }))} data-testid="approve-full" /> <span>The full words of its pages may be kept and downloaded.</span></label>
        <div className="form-grid">
          <Text label="At most this many pages" value={f.pages} onChange={set("pages")} type="number" />
          <Text label="Seconds between two pages" value={f.wait} onChange={set("wait")} type="number" hint="From 0 to 60." />
        </div>
        <Text label="Note" value={f.note} onChange={set("note")} max={500} testId="approve-note" />
        {a.error ? <Outcome a={a} testId="approve" /> : null}
      </div>
    </ConfirmDialog>
  );
}
