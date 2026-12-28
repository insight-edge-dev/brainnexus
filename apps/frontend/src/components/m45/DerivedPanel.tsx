"use client";

/**
 * Mission 45 (official capabilities C032 and C051): the finished piece in another language, and a Short from a long video. A person
 * writes the translation; whole points go into the Short. A planned Short is cut
 * out of the stored film, or asked for as a new one. Another person accepts each. Nothing here orders or posts.
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { DerivedCut, DerivedTerm, DerivedVersion, DerivedView } from "../../contracts/generated";
import { contentMediaUrl } from "../../lib/content-client";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { passportApi } from "../../lib/passport-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ReasonDialog, RoleNote, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { Notice } from "../ui/primitives";

type Run = (fn: () => Promise<unknown>, done: string) => void;
const STATE = { draft: ["Waits for another person", "badge-warn"], accepted: ["Accepted", "badge-ok"], rejected: ["Sent back", "badge-bad"] } as const;

export function DerivedPanel({ mode, contentId, tenant }: { mode: ApiMode; contentId: string; tenant: string | null }) {
  const load = useCallback(() => passportApi.derived(contentId, tenant), [contentId, tenant]);
  const s = useSandbox<DerivedView>(mode, load);
  const a = useAction();
  const run: Run = (fn, done) =>
    void a.run(async () => {
      await fn();
      s.refresh();
      return done;
    });
  return (
    <div className="stack" data-testid="derived">
      <ActionStatus a={a} testId="derived-action" />
      <SectionGate state={s.state} retry={s.retry} what="Languages and Shorts" testId="derived-state">
        {(d) => (
          <>
            <RoleNote reason={d.why_not} testId="derived-why" />
            <Translations key={d.translations.map((x) => `${x.derived_id}${x.revision}`).join()} d={d} busy={a.busy} run={run} contentId={contentId} />
            <Shorts d={d} busy={a.busy} run={run} contentId={contentId} tenant={tenant} />
          </>
        )}
      </SectionGate>
    </div>
  );
}

function Head({ x }: { x: DerivedVersion }) {
  const [label, badge] = STATE[x.state];
  return (
    <>
      <p className="row small" style={{ margin: 0, gap: "0.5rem", flexWrap: "wrap" }}>
        <span className={`badge ${badge}`} data-testid="derived-badge">{label}</span>
        {x.outdated ? <span className="badge badge-bad">Out of date</span> : null}
        <span className="muted">Revision {x.revision}, {formatUtc(x.created_at)}</span>
      </p>
      {x.outdated ? <Notice tone="warn">The piece changed after this was made. Make it again.</Notice> : null}
      {x.problems.length ? <ul className="small field-error" style={{ margin: 0 }} data-testid="derived-problems">{x.problems.map((b) => <li key={b}>{b}</li>)}</ul> : null}
      {x.decision_note ? <p className="small" style={{ margin: 0 }}>{label}: {x.decision_note}</p> : null}
    </>
  );
}

function Decide({ x, busy, run, contentId, accept }: { x: DerivedVersion; busy: boolean; run: Run; contentId: string; accept: string }) {
  const [ask, setAsk] = useState<boolean | null>(null);
  if (x.state !== "draft") return null;
  return (
    <>
      <span className="btn-row">
        <button type="button" className="btn btn-primary btn-sm" disabled={!!x.decide_blocked || busy} onClick={() => setAsk(true)} data-testid={`${x.kind}-accept`}>Accept</button>
        <button type="button" className="btn btn-sm" disabled={!!x.decide_blocked || busy} onClick={() => setAsk(false)} data-testid={`${x.kind}-reject`}>Send back</button>
      </span>
      {x.decide_blocked ? <p className="small muted" style={{ margin: 0 }} data-testid="derived-blocked">{x.decide_blocked}</p> : null}
      {ask !== null ? (
        <ReasonDialog title={ask ? "Accept" : "Send back"} confirmLabel={ask ? "Accept" : "Send back"} minLength={5} busy={busy} onCancel={() => setAsk(null)} onConfirm={(note) => { run(() => passportApi.decideDerived(contentId, x.derived_id, x.revision, ask, note), ask ? "Accepted." : "Sent back."); setAsk(null); }}>
          <p>{ask ? accept : "The person who made it sees your reason and can change it."}</p>
        </ReasonDialog>
      ) : null}
    </>
  );
}

function Translations({ d, busy, run, contentId }: { d: DerivedView; busy: boolean; run: Run; contentId: string }) {
  const id = useId();
  const [language, setLanguage] = useState(d.languages[0]?.key ?? "");
  const [edit, setEdit] = useState(false);
  const have = d.translations.find((x) => x.language === language);
  return (
    <section className="card" data-testid="translations" aria-labelledby={`${id}-h`}>
      <div className="card-head">
        <h2 id={`${id}-h`}>Other languages</h2>
        <span className="small muted">Written by a person, read by another one. No computer translates here.</span>
      </div>
      <div className="card-body stack">
        {d.sample || !d.lines.length ? (
          <p className="small muted" style={{ margin: 0 }} data-testid="translation-none">{d.sample ? "This is a practice run without words of its own, so there is nothing to translate." : "There are no words to translate yet."}</p>
        ) : (
          <>
            {d.languages.length > 1 ? (
              <div className="field">
                <label htmlFor={`${id}-l`}>Language</label>
                <select id={`${id}-l`} className="select" value={language} onChange={(e) => { setLanguage(e.target.value); setEdit(false); }}>
                  {d.languages.map((l) => <option key={l.key} value={l.key}>{l.label}</option>)}
                </select>
              </div>
            ) : (
              <strong className="small">{d.languages[0]?.label}</strong>
            )}
            {have ? (
              <div className="stack" data-testid="translation" data-state={have.state}>
                <Head x={have} />
                <dl className="small" lang={have.language} style={{ margin: 0 }}>
                  {d.lines.map((l) => (
                    <div key={l.key} style={{ marginBottom: "0.4rem" }}>
                      <dt className="muted" lang={d.language}>{l.label}: {l.text}</dt>
                      <dd style={{ margin: 0 }}>{have.body.words?.[l.key] || "Not translated"}</dd>
                    </div>
                  ))}
                </dl>
                <p className="small muted" style={{ margin: 0 }}>Translated by {have.body.translator}.</p>
                <Decide x={have} busy={busy} run={run} contentId={contentId} accept={`You have read the text in ${have.language_label} and it says the same as the original.`} />
                {have.state === "accepted" && !have.outdated ? (
                  <span className="btn-row">
                    {have.body.subtitles ? (
                      <a className="btn btn-sm" href={`data:text/vtt;charset=utf-8,${encodeURIComponent(have.body.subtitles)}`} download={`subtitles-${have.language}.vtt`} data-testid="translation-subtitles">Download the subtitles</a>
                    ) : null}
                    {d.can_change ? (
                      <button type="button" className="btn btn-sm" disabled={busy} data-testid="translation-native" onClick={() => run(() => passportApi.makeNative(contentId, "whatsapp", "text", have.language), `The WhatsApp text in ${have.language_label} is in the Platforms tab. It needs its own approval.`)}>
                        Make the WhatsApp text in {have.language_label}
                      </button>
                    ) : null}
                  </span>
                ) : null}
                {have.body.subtitles && have.state === "accepted" ? <p className="small muted" style={{ margin: 0 }}>The times in the subtitles are calculated from the length of the lines. Check them against the finished video.</p> : null}
              </div>
            ) : (
              <p className="small muted" style={{ margin: 0 }} data-testid="translation-none">No translation yet.</p>
            )}
            {d.can_change ? (
              edit ? (
                <TranslationForm key={language} d={d} have={have} language={language} busy={busy} onClose={() => setEdit(false)} run={run} contentId={contentId} />
              ) : (
                <div><button type="button" className="btn btn-sm" onClick={() => setEdit(true)} data-testid="translation-edit">{have ? "Change the translation" : "Write the translation"}</button></div>
              )
            ) : null}
          </>
        )}
      </div>
    </section>
  );
}

function TranslationForm({ d, have, language, busy, run, onClose, contentId }: { d: DerivedView; have?: DerivedVersion; language: string; busy: boolean; run: Run; onClose: () => void; contentId: string }) {
  const id = useId();
  const here = d.lines.map((l) => l.text).join(" ").toLowerCase();
  const known = (d.word_lists[language] ?? []).filter((t) => here.includes(t.source.toLowerCase())); // the word list of the brand, as far as this piece uses it
  const guide = d.guides.find((g) => g.language === language);
  const [words, setWords] = useState<Record<string, string>>(have?.body.words ?? {});
  const [terms, setTerms] = useState<DerivedTerm[]>(have?.body.terms ?? known);
  const [translator, setTranslator] = useState(have?.body.translator ?? "");
  const used = terms.filter((t) => t.source.trim() && t.target.trim());
  return (
    <form
      className="stack"
      data-testid="translation-form"
      onSubmit={(e) => {
        e.preventDefault();
        run(() => passportApi.translate(contentId, { language, words: Object.fromEntries(d.lines.map((l) => [l.key, words[l.key] ?? ""])), terms: used, translator: translator.trim() }), "Stored. Look below whether something is still missing.");
      }}
    >
      {guide ? <p className="small" style={{ margin: 0 }} data-testid="translation-guide"><strong>Guide {guide.name}</strong>: {guide.text}</p> : null}
      {d.lines.map((l) => (
        <div key={l.key} className="field">
          <label htmlFor={`${id}-${l.key}`}>{l.label}: <span className="muted" lang={d.language}>{l.text}</span></label>
          <textarea id={`${id}-${l.key}`} className="textarea" lang={language} rows={2} maxLength={2000} value={words[l.key] ?? ""} onChange={(e) => setWords({ ...words, [l.key]: e.target.value })} data-testid={`translation-${l.key}`} />
        </div>
      ))}
      <fieldset style={{ border: 0, margin: 0, padding: 0 }} className="stack">
        <legend className="small" style={{ fontWeight: 600 }}>Words that are always translated the same way (optional)</legend>
        {!have && known.length ? <p className="small muted" style={{ margin: 0 }} data-testid="translation-known">Filled in from accepted translations of this brand.</p> : null}
        {terms.map((t, i) => (
          <div key={i} className="toolbar">
            <input className="input" aria-label={`Word ${i + 1}`} maxLength={80} value={t.source} onChange={(e) => setTerms(terms.map((x, j) => (j === i ? { ...x, source: e.target.value } : x)))} />
            <input className="input" aria-label={`Translation of word ${i + 1}`} lang={language} maxLength={80} value={t.target} onChange={(e) => setTerms(terms.map((x, j) => (j === i ? { ...x, target: e.target.value } : x)))} />
            <button type="button" className="btn btn-sm" onClick={() => setTerms(terms.filter((_, j) => j !== i))}>Remove</button>
          </div>
        ))}
        <div><button type="button" className="btn btn-sm" onClick={() => setTerms([...terms, { source: "", target: "" }])}>Add a word</button></div>
      </fieldset>
      <div className="field">
        <label htmlFor={`${id}-t`}>Who translated it?</label>
        <input id={`${id}-t`} className="input" maxLength={120} value={translator} onChange={(e) => setTranslator(e.target.value)} data-testid="translation-translator" />
      </div>
      <span className="btn-row">
        <button type="submit" className="btn btn-primary btn-sm" disabled={translator.trim().length < 3 || busy} data-testid="translation-save">Store</button>
        <button type="button" className="btn btn-sm" onClick={onClose}>Close</button>
      </span>
    </form>
  );
}

/** The cut Short itself, to be watched, and what was checked about exactly this file. */
function CutFilm({ cut, contentId, tenant }: { cut: DerivedCut; contentId: string; tenant: string | null }) {
  const url = (sha: string, kind: "preview" | "download" = "preview") => contentMediaUrl(contentId, sha, kind, tenant) ?? undefined;
  return (
    <div className="stack" data-testid="short-film" style={{ gap: "0.5rem" }}>
      {cut.synthetic ? <span className="badge badge-warn" style={{ alignSelf: "flex-start" }}>TEST FIXTURE</span> : null}
      <video src={url(cut.files.video)} poster={url(cut.files.poster)} controls playsInline preload="metadata" aria-label="The Short cut out of this film" style={{ width: "100%", maxWidth: 270, aspectRatio: "9 / 16", borderRadius: 8 }} />
      <ul className="small" style={{ margin: 0 }} data-testid="short-checks">{cut.checks.map((c) => <li key={c.key} data-ok={c.ok}>{c.ok ? "Checked" : "Not right"}: {c.text}</li>)}</ul>
      <a className="btn btn-sm" style={{ alignSelf: "flex-start" }} href={url(cut.files.srt, "download")} download="captions.srt">Download the captions</a>
    </div>
  );
}

function Shorts({ d, busy, run, contentId, tenant }: { d: DerivedView; busy: boolean; run: Run; contentId: string; tenant: string | null }) {
  const have = d.shorts[0];
  const [points, setPoints] = useState<number[] | null>(null);
  const chosen = points ?? have?.body.points ?? [];
  const plan = (p: number[] | null, done: string) => run(async () => { await passportApi.planShort(contentId, p); setPoints(null); }, done);
  return (
    <section className="card" data-testid="shorts" aria-labelledby="shorts-h">
      <div className="card-head">
        <h2 id="shorts-h">A Short from this video</h2>
        <span className="small muted">Whole points in their order. Nothing is cut in the middle.</span>
      </div>
      <div className="card-body stack">
        {d.short_reason ? (
          <p className="small muted" style={{ margin: 0 }} data-testid="short-none">{d.short_reason}</p>
        ) : (
          <>
            {have ? (
              <div className="stack" data-testid="short" data-state={have.state}>
                <Head x={have} />
                <p className="small" style={{ margin: 0 }} data-testid="short-length">{have.body.cut ? `${have.body.seconds} seconds long; at most ${have.body.most_seconds} are allowed.` : `About ${have.body.seconds} of at most ${have.body.most_seconds} seconds, calculated from the number of words.`}</p>
                {have.body.cut ? <CutFilm cut={have.body.cut} contentId={contentId} tenant={tenant} /> : null}
                <ol className="small" style={{ margin: 0 }}>{(have.body.parts ?? []).map((x) => <li key={x.key}><strong>{x.label}</strong> ({x.seconds} s): {x.text}</li>)}</ol>
                {!have.body.cut && have.state === "draft" && !have.outdated && d.can_change ? (
                  <div className="stack" style={{ gap: "0.3rem" }}>
                    <div><button type="button" className="btn btn-primary btn-sm" disabled={busy} data-testid="short-cut" onClick={() => run(() => passportApi.cutShort(contentId, have.derived_id, have.revision), "The Short is cut out of the film. Another person watches it now.")}>Cut it out of this film (free)</button></div>
                    <span className="small muted">{busy ? "This takes about a minute." : "The film itself is used: its pictures, its voice and new captions in an upright picture. Nothing is ordered. Or accept the plan below, and a new Short is asked for."}</span>
                  </div>
                ) : null}
                <Decide x={have} busy={busy} run={run} contentId={contentId} accept={have.body.cut ? "You have watched the Short from start to end. It can then be used as an upright version, which needs its own approval." : "A content request for a new Short is made. Whether and when it is produced, and what it costs, is decided there."} />
                {have.body.cut && have.state === "accepted" && !have.outdated && d.can_change ? (
                  <div><button type="button" className="btn btn-sm" disabled={busy} data-testid="short-native" onClick={() => run(() => passportApi.makeNative(contentId, "youtube", "short"), "The YouTube Short is in the Platforms tab. It needs its own approval.")}>Make the YouTube Short from it</button></div>
                ) : null}
                {have.request_id ? <p className="small" style={{ margin: 0 }}><Link href="/content/requests" data-testid="short-request">The request for this Short</Link> waits in the content requests.</p> : null}
              </div>
            ) : null}
            {d.can_change ? (
              <>
                <fieldset className="stack" style={{ border: 0, margin: 0, padding: 0, gap: "0.3rem" }}>
                  <legend className="small" style={{ fontWeight: 600 }}>Which points go into the Short?</legend>
                  {d.short_choices.map((c) => (
                    <label key={c.number} className="row small" style={{ gap: "0.4rem" }}>
                      <input type="checkbox" checked={chosen.includes(c.number)} onChange={(e) => setPoints(e.target.checked ? [...chosen, c.number] : chosen.filter((n) => n !== c.number))} data-testid={`short-point-${c.number}`} /> {c.heading} <span className="muted">({c.seconds} s)</span>
                    </label>
                  ))}
                </fieldset>
                <span className="btn-row">
                  <button type="button" className="btn btn-sm" disabled={busy} onClick={() => plan(null, "Planned with as many points as fit.")} data-testid="short-auto">Choose for me</button>
                  <button type="button" className="btn btn-primary btn-sm" disabled={busy || !chosen.length} onClick={() => plan(chosen, "Stored.")} data-testid="short-save">Store this choice</button>
                </span>
              </>
            ) : null}
          </>
        )}
      </div>
    </section>
  );
}
