"use client";

/**
 * How the voices of a brand say its names and abbreviations (Mission 44, beyond RC4). Only what the voice reads changes: the
 * script, the captions and what is approved keep the written word. Numbers are always read as they are written.
 */
import { useCallback, useId, useState, type FormEvent } from "react";
import type { StudioPronunciations } from "../../contracts/generated";
import { languageText, studioApi } from "../../lib/studio-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import type { Desk } from "./parts";

export function Pronunciations({ desk }: { desk: Desk }) {
  const id = useId();
  const { tenant, brand } = desk.at;
  const load = useCallback(() => studioApi.pronunciations({ tenant, brand }), [tenant, brand]);
  const res = useSandbox<StudioPronunciations>(desk.mode, load);
  const a = useAction();
  const [written, setWritten] = useState("");
  const [spoken, setSpoken] = useState("");
  const [language, setLanguage] = useState("");
  const [done, setDone] = useState<string | null>(null);
  const run = async (what: () => Promise<unknown>, said: string) => {
    setDone(null);
    const ok = await a.run(async () => void (await what()));
    if (ok) {
      setDone(said);
      res.refresh();
    }
    return ok;
  };
  const add = async (e: FormEvent) => {
    e.preventDefault();
    const w = written.trim();
    if (await run(() => studioApi.setPronunciation({ tenant, brand }, { written: w, spoken: spoken.trim(), language: language === "en" || language === "hi" ? language : null }), `“${w}” was saved. It counts for pieces planned from now on.`)) {
      setWritten("");
      setSpoken("");
    }
  };
  return (
    <section className="card" aria-labelledby={`${id}-h`} data-testid="pronunciations">
      <div className="card-head">
        <h2 id={`${id}-h`}>Pronunciation</h2>
      </div>
      <div className="card-body stack">
        <p className="small muted">How this brand&rsquo;s names and abbreviations are said by ElevenLabs voices. Script, captions and approval keep the written word; numbers are always read as they are written.</p>
        <SectionGate state={res.state} retry={res.retry} what="Pronunciations" testId="pronunciations-gate">
          {(p) => (
            <>
              {p.items.length ? (
                <ul className="as-settings">
                  {p.items.map((x) => (
                    <li key={x.pronunciation_id} className="as-setting" data-testid="pronunciation">
                      <strong>{x.written}</strong>
                      <span>
                        said as &ldquo;{x.spoken}&rdquo; <span className="small muted">{x.language ? languageText(x.language) : "every language"}</span>
                      </span>
                      {p.may_change ? (
                        <button type="button" className="btn btn-sm btn-ghost" disabled={a.busy} aria-label={`Remove ${x.written}`} onClick={() => void run(() => studioApi.endPronunciation({ tenant, brand }, x.pronunciation_id), `“${x.written}” is said as it is written again.`)} data-testid="pronunciation-end">
                          Remove
                        </button>
                      ) : null}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="small" data-testid="pronunciations-empty">No entry: every word is said as the voice reads it.</p>
              )}
              {p.may_change && p.items.length < p.most ? (
                <form className="as-search" onSubmit={(e) => void add(e)}>
                  <div className="field">
                    <label htmlFor={`${id}-w`}>Written</label>
                    <input id={`${id}-w`} className="input" required minLength={2} maxLength={60} value={written} placeholder="SIP" onChange={(e) => setWritten(e.target.value)} data-testid="pronunciation-written" />
                  </div>
                  <div className="field">
                    <label htmlFor={`${id}-s`}>Said as</label>
                    <input id={`${id}-s`} className="input" required maxLength={120} value={spoken} placeholder="S I P" onChange={(e) => setSpoken(e.target.value)} data-testid="pronunciation-spoken" />
                  </div>
                  <div className="field">
                    <label htmlFor={`${id}-l`}>In</label>
                    <select id={`${id}-l`} className="select" value={language} onChange={(e) => setLanguage(e.target.value)} data-testid="pronunciation-language">
                      <option value="">Every language</option>
                      <option value="en">English</option>
                      <option value="hi">Hindi</option>
                    </select>
                  </div>
                  <button type="submit" className="btn btn-sm btn-primary" disabled={a.busy || written.trim().length < 2 || !spoken.trim()} data-testid="pronunciation-add">
                    Add
                  </button>
                </form>
              ) : null}
              {!p.may_change ? <p className="small muted">The client&rsquo;s administrator or a Super Admin changes this list.</p> : null}
            </>
          )}
        </SectionGate>
        <ActionStatus a={{ done: a.error ? null : done, error: a.error }} testId="pronunciations" />
      </div>
    </section>
  );
}
