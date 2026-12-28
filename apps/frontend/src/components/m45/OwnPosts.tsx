"use client";

/**
 * Mission 45 (C099, C098, C096): posts that are no version of one piece. The overview joins the published pieces of a week with their
 * links; the update of a day tells its approved news word for word; the question asks the audience which topics they want. Each has a
 * check and an approval of its own, and a person posts it.
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { OfferedNews, OfferedPage, OwnPost, OwnPostsView as View, PollIn, PublicPiece } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { postsApi } from "../../lib/passport-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ConnectedOnly, RoleNote, ScopeBar, useAction, useWorkspaceScope } from "../m37/common";
import { SectionGate } from "../m41/common";
import { NoBrandInScope } from "../m41ld/common";
import { EmptyState, PageHeader } from "../ui/primitives";
import { Broadcasts } from "./Broadcasts";
import { Version, type Act } from "./NativePanel";

const DAY = 86_400_000;
const iso = (d: Date) => d.toISOString().slice(0, 10);
const plus = (day: string, n: number) => iso(new Date(Date.parse(`${day}T00:00:00Z`) + n * DAY));
export const mondayOf = (day: string) => plus(day, -((new Date(`${day}T00:00:00Z`).getUTCDay() + 6) % 7));
const shown = (day: string) => new Date(`${day}T00:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const span = (week: string) => `${shown(week)} to ${shown(plus(week, 6))}`;
const PLATFORM: Record<string, string> = { youtube: "YouTube", whatsapp: "WhatsApp" };

export function OwnPostsView({ mode }: { mode: ApiMode }) {
  return (
    <>
      <PageHeader eyebrow="Content" title="Overviews, news and questions" subtitle="Posts that join several pieces or news items, or ask your audience, and the preparation of a live broadcast. Nothing is posted or started from here." />
      {mode === "connected-sandbox" ? <Posts mode={mode} /> : <ConnectedOnly what="This page" />}
    </>
  );
}

function Posts({ mode }: { mode: ApiMode }) {
  const scope = useWorkspaceScope(mode);
  const { settled, brandId, tenantParam } = scope;
  const load = useCallback(() => (settled && brandId ? postsApi.view(brandId, tenantParam) : new Promise<View>(() => {})), [settled, brandId, tenantParam]);
  const s = useSandbox<View>(mode, load);
  const a = useAction();
  const [form, setForm] = useState<"" | "overview" | "digest" | "question">("");
  const act: Act = (fn, done, after) =>
    void a
      .run(async () => {
        const answer = await fn();
        s.refresh();
        return typeof done === "string" ? done : done(answer);
      })
      .then((ok) => {
        if (ok) after?.();
      });
  return (
    <div className="stack" data-testid="own-posts">
      <ScopeBar scope={scope} />
      <ActionStatus a={a} testId="own-action" />
      {settled && !brandId ? (
        <NoBrandInScope scope={scope} testId="own-no-brand" />
      ) : (
        <SectionGate state={s.state} retry={s.retry} what="Overviews and questions" testId="own-state">
          {(d) => (
            <>
              <RoleNote reason={d.why_not} testId="own-why-not" />
              {d.can_change ? (
                <section className="card">
                  <div className="card-head">
                    <h2>Make a new one</h2>
                    <span className="btn-row">
                      <button type="button" className="btn" aria-expanded={form === "overview"} onClick={() => setForm(form === "overview" ? "" : "overview")} data-testid="own-new-overview">
                        Overview of a week
                      </button>
                      <button type="button" className="btn" disabled={!!d.brand_only} aria-expanded={form === "digest"} onClick={() => setForm(form === "digest" ? "" : "digest")} data-testid="own-new-digest">
                        News of a day
                      </button>
                      <button type="button" className="btn" disabled={!!d.brand_only} aria-expanded={form === "question"} onClick={() => setForm(form === "question" ? "" : "question")} data-testid="own-new-question">
                        Question to the audience
                      </button>
                    </span>
                  </div>
                  {d.brand_only ? <div className="card-pad" style={{ paddingTop: 0 }}><RoleNote reason={d.brand_only} testId="own-brand-only" /></div> : null}
                  {form ? (
                    <div className="card-body">
                      {form === "overview" ? (
                        <OverviewForm d={d} busy={a.busy} onCancel={() => setForm("")} onSave={(b) => act(() => postsApi.overview({ brand_id: d.brand_id, ...b }), "Made. Read it, then ask for approval.", () => setForm(""))} />
                      ) : form === "digest" ? (
                        <DigestForm d={d} busy={a.busy} onCancel={() => setForm("")} onSave={(b) => act(() => postsApi.digest({ brand_id: d.brand_id, ...b }), "Made. Read it, then ask for approval.", () => setForm(""))} />
                      ) : (
                        <QuestionForm d={d} busy={a.busy} onCancel={() => setForm("")} onSave={(b, platform) => act(() => postsApi.question({ brand_id: d.brand_id, platform, ...b }), "Saved. Read it, then ask for approval.", () => setForm(""))} />
                      )}
                    </div>
                  ) : null}
                </section>
              ) : null}
              {d.posts.length ? (
                d.posts.map((v) => <Post key={`${v.native_id}:${v.revision}`} v={v} d={d} a={a} act={act} />)
              ) : (
                <EmptyState icon="calendar" title="Nothing here yet" testId="own-empty">
                  {d.pieces.length ? (d.brand_only ? "Join the pieces of a week." : "Join the pieces of a week or the news of a day, or ask your audience a question.") : `An overview needs a piece that is published.${d.brand_only ? "" : " You can already prepare a question."}`}
                  {!d.news.some((n) => n.day === d.today || n.day === plus(d.today, -1)) ? (
                    <span data-testid="own-empty-news">
                      {" "}The news of a day needs news of that day, or of the day before, that a second person approved.
                      {d.can_change ? <> It is entered under <Link href="/research">Research</Link> and approved under <Link href="/approvals">Approvals</Link>.</> : null}
                    </span>
                  ) : null}
                </EmptyState>
              )}
            </>
          )}
        </SectionGate>
      )}
      {settled && brandId ? <Broadcasts mode={mode} brandId={brandId} tenant={tenantParam} /> : null}
    </div>
  );
}

function Post({ v, d, a, act }: { v: OwnPost; d: View; a: ReturnType<typeof useAction>; act: Act }) {
  const saved = "Saved. This revision needs its own approval.";
  const at = { brand_id: d.brand_id, revision: v.revision };
  return (
    <Version
      v={v}
      contentId={v.content_id}
      brandId={d.brand_id}
      can={d.can_change && !v.not_yours}
      a={a}
      act={act}
      ops={{
        ask: () => postsApi.ask(v.native_id, d.brand_id, v.revision),
        withdraw: (note) => postsApi.withdraw(v.native_id, d.brand_id, v.revision, note),
        form: (close) =>
          v.week ? (
            <OverviewForm d={d} have={v} busy={a.busy} onCancel={close} onSave={({ picks, intro, closing, pages }) => act(() => postsApi.changeOverview(v.native_id, { ...at, picks, intro, closing, pages }), saved, close)} />
          ) : v.day ? (
            <DigestForm d={d} have={v} busy={a.busy} onCancel={close} onSave={({ picks, intro, closing, pages }) => act(() => postsApi.changeDigest(v.native_id, { ...at, picks, intro, closing, pages }), saved, close)} />
          ) : (
            <QuestionForm d={d} have={v} busy={a.busy} onCancel={close} onSave={(b) => act(() => postsApi.changeQuestion(v.native_id, { ...at, ...b }), saved, close)} />
          ),
      }}
    >
      {d.can_change && !v.withdrawn ? <RoleNote reason={v.not_yours ?? null} testId="own-not-yours" /> : null}
      {v.week ? (
        <div className="small" data-testid="own-links">
          <span className="muted">Week {span(v.week)}. Open each link before you approve:</span>
          <ul style={{ margin: "0.25rem 0 0" }}>
            {v.entries.map((e) => (
              <li key={e.content_id} style={{ overflowWrap: "anywhere" }}>
                <a href={e.link} target="_blank" rel="noreferrer">{e.title}</a>
              </li>
            ))}
            {v.pages.map((p) => (
              <li key={p.url} style={{ overflowWrap: "anywhere" }}>
                <a href={p.url} target="_blank" rel="noreferrer">{p.purpose}</a>
              </li>
            ))}
          </ul>
        </div>
      ) : v.day ? (
        <div className="small" data-testid="own-news">
          <span className="muted">News of {shown(v.day)}. A person posts it by hand while all of it is true:</span>
          <ul style={{ margin: "0.25rem 0 0" }}>
            {v.news.map((n) => (
              <li key={newsKey(n)} style={{ overflowWrap: "anywhere" }}>
                {n.topic} <span className="muted">· true until {moment(n.expires_at)} · seen at {n.seen_by.join(", ")}</span>
              </li>
            ))}
            {v.pages.map((p) => (
              <li key={p.url} style={{ overflowWrap: "anywhere" }}>
                <a href={p.url} target="_blank" rel="noreferrer">{p.purpose}</a>
              </li>
            ))}
          </ul>
        </div>
      ) : (
        <p className="small muted" style={{ margin: 0 }} data-testid="own-question-notes">
          {v.poll_multiple ? "People may choose several answers. " : "People choose one answer. "}
          {v.poll_ends_on ? `Last day: ${shown(v.poll_ends_on)}. A person closes it or stops counting; the application cannot end it. ` : "No last day. "}
          Purpose, not published: {v.purpose} The answers are not reported.
        </p>
      )}
    </Version>
  );
}

const newsKey = (n: { run_id: string; signal_id: string }) => `${n.run_id}:${n.signal_id}`;
const moment = (at: string) => `${new Date(at).toLocaleString("en-GB", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "UTC" })} UTC`;
type NewsParts = { day: string; picks: { run_id: string; signal_id: string }[]; intro: string | null; closing: string | null; pages: string[] };

function DigestForm({ d, have, busy, onSave, onCancel }: { d: View; have?: OwnPost; busy: boolean; onSave: (b: NewsParts) => void; onCancel: () => void }) {
  const id = useId();
  const [day, setDay] = useState(have?.day ?? d.today);
  const mine = (have?.news ?? []).map(newsKey);
  const own = (have?.news ?? []).filter((n) => !d.news.some((x) => newsKey(x) === newsKey(n)));
  const free = (n: OfferedNews) => !n.why_not || mine.includes(newsKey(n)); // what this update tells itself may stay in it
  const here = d.news.filter((n) => n.day === day);
  const [off, setOff] = useState<string[]>(() => (have ? d.news.map(newsKey).filter((k) => !mine.includes(k)) : []));
  const [intro, setIntro] = useState(have?.intro ?? "");
  const [closing, setClosing] = useState(have?.closing ?? "");
  const [led, setLed] = useState<string[]>(() => (have?.pages ?? []).map((p) => p.url));
  const chosen = here.filter((n) => free(n) && !off.includes(newsKey(n)));
  const offered = d.pages.filter((p) => !p.languages?.length || !chosen.length || p.languages.includes(chosen[0].language));
  const pages = offered.map((p) => p.url).filter((u) => led.includes(u));
  const missing = !here.some(free) ? "Without approved news there is nothing to tell." : !chosen.length ? "Choose at least one item." : new Set(chosen.map((n) => n.language)).size > 1 ? "Choose items in one language." : chosen.length > 10 ? "At most 10 items." : pages.length > d.most_pages ? `At most ${d.most_pages} useful pages.` : null;
  return (
    <form
      className="stack"
      data-testid="own-digest-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (!missing) onSave({ day, picks: chosen.map((n) => ({ run_id: n.run_id, signal_id: n.signal_id })), intro: intro.trim() || null, closing: closing.trim() || null, pages });
      }}
    >
      {have ? (
        <p className="small" style={{ margin: 0 }}>News of {shown(day)}</p>
      ) : (
        <div className="field">
          <label htmlFor={`${id}-d`}>Day</label>
          <select id={`${id}-d`} className="select" value={day} onChange={(e) => setDay(e.target.value)} data-testid="own-day">
            <option value={d.today}>Today, {shown(d.today)}</option>
            <option value={plus(d.today, -1)}>Yesterday, {shown(plus(d.today, -1))}</option>
          </select>
        </div>
      )}
      <fieldset className="stack" style={{ border: 0, margin: 0, padding: 0 }}>
        <legend className="small">Approved news of this day, told word for word</legend>
        {own.length ? <p className="small" role="note">Not approved any more, so not in the next revision: {own.map((n) => n.topic).join(", ")}.</p> : null}
        {here.length === 0 ? (
          <p className="small muted" style={{ margin: 0 }} data-testid="own-no-news">
            No news of this day is approved, so nothing is made. News is entered on the page <Link href="/research">Research</Link> and approved by a second person under <Link href="/approvals">Approvals</Link>.
          </p>
        ) : null}
        {here.map((n) => (
          <label key={newsKey(n)} className="row small" style={{ gap: "0.5rem", alignItems: "flex-start", flexWrap: "nowrap" }} data-testid="own-news-item">
            <input
              type="checkbox"
              checked={free(n) && !off.includes(newsKey(n))}
              disabled={!free(n)}
              onChange={(e) => setOff(e.target.checked ? off.filter((k) => k !== newsKey(n)) : [...off, newsKey(n)])}
            />
            <span style={{ overflowWrap: "anywhere" }}>
              <strong>{n.topic}</strong>
              {n.claim ? <span style={{ display: "block" }}>{n.claim}</span> : null}
              <span className="muted" style={{ display: "block" }}>
                Seen at {n.seen_by.join(", ")} · true until {moment(n.expires_at)}
                {free(n) ? "" : ` · ${n.why_not}`}
              </span>
            </span>
          </label>
        ))}
      </fieldset>
      <div className="field">
        <label htmlFor={`${id}-i`}>First words (optional)</label>
        <textarea id={`${id}-i`} className="textarea" rows={2} maxLength={600} value={intro} onChange={(e) => setIntro(e.target.value)} />
      </div>
      <PageChoice offered={offered} led={led} setLed={setLed} />
      <div className="field">
        <label htmlFor={`${id}-c`}>Last words (optional)</label>
        <textarea id={`${id}-c`} className="textarea" rows={2} maxLength={600} value={closing} onChange={(e) => setClosing(e.target.value)} />
      </div>
      <Buttons busy={busy} missing={missing} label={have ? "Save as a new revision" : "Make the update"} onCancel={onCancel} testId="own-digest-save" />
    </form>
  );
}

type Parts = { week: string; picks: { content_id: string; line: string | null }[]; intro: string | null; closing: string | null; pages: string[] };

function OverviewForm({ d, have, busy, onSave, onCancel }: { d: View; have?: OwnPost; busy: boolean; onSave: (b: Parts) => void; onCancel: () => void }) {
  const id = useId();
  const usable = d.pieces.filter((x) => !x.blocked);
  const [week, setWeek] = useState(() => have?.week ?? mondayOf(usable[0]?.day ?? iso(new Date())));
  const [picked, setPicked] = useState<Record<string, string>>(() =>
    Object.fromEntries(have ? have.entries.map((e) => [e.content_id, e.line]) : usable.filter((x) => mondayOf(x.day) === mondayOf(usable[0].day) && x.language === usable[0].language).slice(0, 10).map((x) => [x.content_id, x.line])),
  );
  const [intro, setIntro] = useState(have?.intro ?? "");
  const [closing, setClosing] = useState(have?.closing ?? "");
  const [led, setLed] = useState<string[]>(() => (have?.pages ?? []).map((p) => p.url));
  const end = plus(week, 6);
  const fits = d.pieces.filter((x) => x.day <= end);
  const chosen = fits.filter((x) => x.content_id in picked && !x.blocked);
  const lost = (have?.entries ?? []).filter((e) => !d.pieces.some((x) => x.content_id === e.content_id));
  const offered = d.pages.filter((p) => !p.languages?.length || !chosen.length || p.languages.includes(chosen[0].language));
  const pages = offered.map((p) => p.url).filter((u) => led.includes(u));
  const inWeek = (x: PublicPiece) => x.day >= week;
  const missing = !chosen.some(inWeek) ? "Choose at least one piece that came out in this week." : new Set(chosen.map((x) => x.language)).size > 1 ? "Choose pieces in one language." : chosen.length > 10 ? "At most 10 pieces." : pages.length > d.most_pages ? `At most ${d.most_pages} useful pages.` : null;
  return (
    <form
      className="stack"
      data-testid="own-overview-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (!missing) onSave({ week, picks: chosen.map((x) => ({ content_id: x.content_id, line: picked[x.content_id].trim() || null })), intro: intro.trim() || null, closing: closing.trim() || null, pages });
      }}
    >
      {have ? (
        <p className="small" style={{ margin: 0 }}>Week {span(week)}</p>
      ) : (
        <div className="field">
          <label htmlFor={`${id}-w`}>A day of the week</label>
          <input id={`${id}-w`} className="input" type="date" value={week} max={iso(new Date())} onChange={(e) => e.target.value && setWeek(mondayOf(e.target.value))} data-testid="own-week" />
          <span className="field-hint">{span(week)}</span>
        </div>
      )}
      <div className="field">
        <label htmlFor={`${id}-i`}>First words (optional)</label>
        <textarea id={`${id}-i`} className="textarea" rows={2} maxLength={600} value={intro} onChange={(e) => setIntro(e.target.value)} data-testid="own-intro" />
      </div>
      <fieldset className="stack" style={{ border: 0, margin: 0, padding: 0 }}>
        <legend className="small">Pieces that everybody can open now</legend>
        {lost.length ? <p className="small" role="note">Not public any more, so not in the next revision: {lost.map((e) => e.title).join(", ")}.</p> : null}
        {fits.length === 0 ? <p className="small muted" data-testid="own-no-pieces">No piece was published and confirmed up to this week, so there is nothing to join.</p> : null}
        {fits.map((x) => (
          <div key={x.content_id} className="stack" style={{ gap: "0.35rem" }} data-testid="own-piece">
            <label className="row small" style={{ gap: "0.5rem", alignItems: "flex-start", flexWrap: "nowrap" }}>
              <input
                type="checkbox"
                checked={x.content_id in picked && !x.blocked}
                disabled={!!x.blocked}
                onChange={(e) => {
                  const rest = Object.fromEntries(Object.entries(picked).filter(([k]) => k !== x.content_id));
                  setPicked(e.target.checked ? { ...rest, [x.content_id]: x.line } : rest);
                }}
              />
              <span>
                <strong>{x.title}</strong>
                <span className="muted" style={{ display: "block" }}>
                  {inWeek(x) ? "In this week" : "Earlier piece, as an extra"} · {shown(x.day)} · {PLATFORM[x.platform] ?? x.platform}
                  {x.blocked ? ` · ${x.blocked}` : ""}
                </span>
              </span>
            </label>
            {x.content_id in picked && !x.blocked ? (
              <textarea className="textarea" rows={2} maxLength={400} aria-label={`Line about ${x.title}`} value={picked[x.content_id]} onChange={(e) => setPicked({ ...picked, [x.content_id]: e.target.value })} data-testid="own-line" />
            ) : null}
          </div>
        ))}
      </fieldset>
      <PageChoice offered={offered} led={led} setLed={setLed} />
      <div className="field">
        <label htmlFor={`${id}-c`}>Last words (optional)</label>
        <textarea id={`${id}-c`} className="textarea" rows={2} maxLength={600} value={closing} onChange={(e) => setClosing(e.target.value)} />
      </div>
      <Buttons busy={busy} missing={missing} label={have ? "Save as a new revision" : "Make the overview"} onCancel={onCancel} testId="own-overview-save" />
    </form>
  );
}

function QuestionForm({ d, have, busy, onSave, onCancel }: { d: View; have?: OwnPost; busy: boolean; onSave: (b: Omit<PollIn, "brand_id" | "platform">, platform: PollIn["platform"]) => void; onCancel: () => void }) {
  const id = useId();
  const places = d.poll_places.filter((x) => x.available && x.rules);
  const [where, setWhere] = useState(have?.platform ?? places[0]?.platform ?? "whatsapp");
  const place = places.find((x) => x.platform === where);
  const r = place?.rules ?? { question: 0, answer: 0, least: 0, most: 0 };
  const [b, setB] = useState({ question: have?.body.poll_question ?? "", answers: (have?.body.poll_options ?? []).join("\n"), purpose: have?.purpose ?? "", ends_on: have?.poll_ends_on ?? "", multiple: have?.poll_multiple ?? false, language: have?.language ?? "en" });
  const answers = b.answers.split("\n").map((x) => x.trim()).filter(Boolean);
  const missing = b.purpose.trim().length < 5 ? "Say what you want to learn." : !b.question.trim() ? "Write the question." : answers.length < r.least || answers.length > r.most ? `Give ${r.least} to ${r.most} answers.` : answers.some((x) => x.length > r.answer) ? `An answer has at most ${r.answer} characters.` : null;
  const off = d.poll_places.filter((x) => !x.available);
  return (
    <form
      className="stack"
      data-testid="own-question-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (!missing) onSave({ question: b.question.trim(), answers, purpose: b.purpose.trim(), ends_on: b.ends_on || null, multiple: b.multiple && !!place?.several, language: b.language as PollIn["language"] }, where as PollIn["platform"]);
      }}
    >
      {have ? null : (
        <div className="field">
          <label htmlFor={`${id}-w`}>Where a person posts it</label>
          <select id={`${id}-w`} className="select" value={where} onChange={(e) => setWhere(e.target.value)} data-testid="own-where">
            {places.map((x) => <option key={x.platform} value={x.platform}>{x.label}</option>)}
          </select>
        </div>
      )}
      <div className="field">
        <label htmlFor={`${id}-p`}>What do you want to learn? (not published)</label>
        <input id={`${id}-p`} className="input" maxLength={500} value={b.purpose} onChange={(e) => setB({ ...b, purpose: e.target.value })} data-testid="own-purpose" />
      </div>
      <div className="field">
        <label htmlFor={`${id}-q`}>Question</label>
        <input id={`${id}-q`} className="input" maxLength={r.question} value={b.question} onChange={(e) => setB({ ...b, question: e.target.value })} data-testid="own-question" />
        <span className="field-hint">One short, neutral question. Ask about topics, never about the person.</span>
      </div>
      <div className="field">
        <label htmlFor={`${id}-a`}>Answers, one per line</label>
        <textarea id={`${id}-a`} className="textarea" rows={4} value={b.answers} onChange={(e) => setB({ ...b, answers: e.target.value })} data-testid="own-answers" />
        <span className="field-hint">{r.least} to {r.most} answers, each at most {r.answer} characters.</span>
      </div>
      <div className="toolbar">
        <div className="field">
          <label htmlFor={`${id}-e`}>Last day (optional)</label>
          <input id={`${id}-e`} className="input" type="date" min={iso(new Date())} value={b.ends_on} onChange={(e) => setB({ ...b, ends_on: e.target.value })} data-testid="own-end" />
        </div>
        <div className="field">
          <label htmlFor={`${id}-l`}>Language</label>
          <select id={`${id}-l`} className="select" value={b.language} onChange={(e) => setB({ ...b, language: e.target.value })}>
            {d.languages.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
          </select>
        </div>
      </div>
      {place?.several ? (
        <label className="row small" style={{ gap: "0.4rem" }}>
          <input type="checkbox" checked={b.multiple} onChange={(e) => setB({ ...b, multiple: e.target.checked })} /> People may choose several answers
        </label>
      ) : (
        <p className="small muted" style={{ margin: 0 }}>People choose one answer there.</p>
      )}
      <p className="small muted" style={{ margin: 0 }} data-testid="own-question-places">
        A person posts it on {place?.label ?? "the platform"} and closes it there. {off.length ? `Not made for ${off.map((x) => x.label).join(", ")}.` : ""}
      </p>
      <Buttons busy={busy} missing={missing} label={have ? "Save as a new revision" : "Save the question"} onCancel={onCancel} testId="own-question-save" />
    </form>
  );
}

function PageChoice({ offered, led, setLed }: { offered: OfferedPage[]; led: string[]; setLed: (v: string[]) => void }) {
  return (
    <fieldset className="stack" style={{ border: 0, margin: 0, padding: 0, gap: "0.35rem" }}>
      <legend className="small">Useful pages (optional)</legend>
      {offered.length ? (
        offered.map((p) => (
          <label key={p.url} className="row small" style={{ gap: "0.5rem", alignItems: "flex-start", flexWrap: "nowrap" }} data-testid="own-page">
            <input type="checkbox" checked={led.includes(p.url)} onChange={(e) => setLed(e.target.checked ? [...led, p.url] : led.filter((u) => u !== p.url))} />
            <span style={{ overflowWrap: "anywhere" }}>
              {p.purpose} <span className="muted">{p.url}</span>
            </span>
          </label>
        ))
      ) : (
        <p className="small muted" style={{ margin: 0 }}>No approved page with a purpose is registered for this brand.</p>
      )}
    </fieldset>
  );
}

function Buttons({ busy, missing, label, onCancel, testId }: { busy: boolean; missing: string | null; label: string; onCancel: () => void; testId: string }) {
  return (
    <div>
      <span className="btn-row">
        <button type="submit" className="btn btn-primary" disabled={busy || !!missing} data-testid={testId}>{label}</button>
        <button type="button" className="btn" disabled={busy} onClick={onCancel}>Cancel</button>
      </span>
      {missing ? <p className="small muted" style={{ margin: "0.4rem 0 0" }}>{missing}</p> : null}
    </div>
  );
}
