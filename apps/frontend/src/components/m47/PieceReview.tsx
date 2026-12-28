"use client";

/** What the three AI agents said about one piece, and whether a routine piece of this brand goes on by itself (PROPOSED ADR-0080). */
import { useCallback, useId, useState, type FormEvent } from "react";
import type { AiReviewModeIn, AiReviewOfPiece, AiReviewSetting } from "../../contracts/generated";
import { SAID, aiGovernanceApi } from "../../lib/ai-governance-client";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { Card } from "../m45/GuardianFrame";
import { Notice } from "../ui/primitives";

const NEXT = {
  routine: ["ok", "This routine piece went on by itself, as this brand allows."], rehearsal: ["info", "A trial with simulated work: it went on by itself, and nothing of it can be published."],
  person: ["info", "A person decides about this piece."],
} as const;

export function PieceReview({ mode, run, tenant, stamp }: { mode: ApiMode; run: string; tenant: string | null; stamp: string }) {
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const load = useCallback(() => aiGovernanceApi.piece(run, tenant), [run, tenant, stamp]);
  const s = useSandbox<AiReviewOfPiece>(mode, load);
  return (
    <Card id="piece-review" title="Check by AI agents" sub="Three agents, none of them made the piece.">
      <SectionGate state={s.state} retry={s.retry} what="The check" testId="piece-review-state">
        {(d) => !d.checked ? <p className="small" style={{ margin: 0 }} data-testid="piece-review-none">{d.mode === "OFF" ? "The check by AI agents is off for this brand." : "This piece was not checked by AI agents."}</p> : (
          <div className="stack" data-testid="piece-review" data-next={d.goes_on}>
            <Notice tone={NEXT[d.goes_on][0]}>{NEXT[d.goes_on][1]}{d.goes_on === "person" && d.why.length ? <ul style={{ margin: 0 }}>{d.why.map((w) => <li key={w}>{w}</li>)}</ul> : null}</Notice>
            {d.simulated ? <Notice tone="warn">A stand-in answered instead of a real model. This is no real check.</Notice> : null}
            {d.checks.map((c) => (
              <div key={c.kind} className="stack small" style={{ gap: "0.25rem" }} data-testid={`piece-review-${c.kind}`} data-result={c.result}>
                <div><strong>{c.title}</strong> <span className={`badge badge-${SAID[c.result][0]}`}>{SAID[c.result][1]}</span>{c.at ? <span className="muted"> {formatUtc(c.at)}</span> : null}</div>
                <ul style={{ margin: 0, paddingLeft: "1.1rem" }}>{c.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
                {c.found.length ? <ul style={{ margin: 0, paddingLeft: "1.1rem" }}>{c.found.map((f, i) => <li key={i} style={{ overflowWrap: "anywhere" }}>“{f.excerpt}”: {f.what}</li>)}</ul> : null}
                {c.model ? <span className="muted">Model: {c.model}{c.same_model_as_maker ? ". The same model also wrote the piece." : ""}</span> : null}
              </div>
            ))}
            <Listening d={d} tenant={tenant} done={s.refresh} />
            <p className="small muted" style={{ margin: 0 }}>{d.publishing}</p>
          </div>
        )}
      </SectionGate>
    </Card>
  );
}

/** A spoken piece that waits for nothing but one person who listens to it. */
function Listening({ d, tenant, done }: { d: AiReviewOfPiece; tenant: string | null; done: () => void }) {
  const a = useAction();
  const id = useId();
  const [name, setName] = useState("");
  const [heard, setHeard] = useState(false);
  const l = d.listening;
  if (l.heard) return <p className="small" style={{ margin: 0 }} data-testid="listening-done">{l.person_name ? `${l.person_name} listened to it` : "A person listened to it with the approval"}{l.at ? `, ${formatUtc(l.at)}` : ""}.</p>;
  if (!l.needed) return null;
  const ready = heard && name.trim().includes(" ");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (ready) void a.run(async () => { await aiGovernanceApi.listened(d.run_id, tenant, { asset_sha256: l.asset_sha256!, person_name: name.trim(), accept: true }); done(); return "Recorded in your name."; });
  };
  return (
    <form className="stack" onSubmit={submit} aria-label="Listen to the piece" data-testid="listening-form">
      <p style={{ margin: 0 }}><strong>One person listens to this piece. Then it goes on by itself.</strong> The program measured level, length and timing. It cannot hear whether a name or a figure is said right.</p>
      {l.may ? (
        <>
          <div className="field"><label htmlFor={`${id}-n`}>Your first and last name</label><input id={`${id}-n`} className="input" autoComplete="name" maxLength={120} value={name} onChange={(e) => setName(e.target.value)} data-testid="listening-name" /></div>
          <label className="check-row"><input type="checkbox" checked={heard} onChange={(e) => setHeard(e.target.checked)} data-testid="listening-accept" /> <span>{l.statement}</span></label>
          <span className="btn-row"><button type="submit" className="btn btn-primary" disabled={!ready || a.busy} data-testid="listening-submit">{a.busy ? "Recording…" : "Record it in my name"}</button></span>
          <p className="small muted" style={{ margin: 0 }}>If something is said wrong, reject the piece or ask for a new version.</p>
        </>
      ) : <p className="small muted" style={{ margin: 0 }}>Somebody who approves pieces and did not make this one does it.</p>}
      <ActionStatus a={a} testId="listening" />
    </form>
  );
}

const MODE = { OFF: ["Off", "off"], REVIEW: ["Agents check, a person decides", "review"], ROUTINE: ["Agents check, routine pieces go on by themselves", "routine"] } as const;

export function ReviewMode({ mode, brand, tenant }: { mode: ApiMode; brand: string; tenant: string | null }) {
  const load = useCallback(() => aiGovernanceApi.setting(brand, tenant), [brand, tenant]);
  const s = useSandbox<AiReviewSetting>(mode, load);
  const a = useAction();
  const id = useId();
  const [f, setF] = useState<{ mode: AiReviewModeIn["mode"] | null; name: string; accept: boolean }>({ mode: null, name: "", accept: false });
  const ready = !!f.mode && f.accept && f.name.trim().includes(" ");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (ready) void a.run(async () => { await aiGovernanceApi.setMode(brand, tenant, { mode: f.mode!, person_name: f.name.trim(), accept: true, days: null }); setF({ mode: null, name: f.name, accept: false }); s.refresh(); return "Recorded in your name."; });
  };
  return (
    <Card id="review-mode" title="Check by AI agents" sub="For every automation of this brand.">
      <SectionGate state={s.state} retry={s.retry} what="The setting" testId="review-mode-state">
        {(d) => (
          <>
            <p style={{ margin: 0 }} data-testid="review-mode" data-mode={d.mode}><strong>{MODE[d.mode][0]}.</strong>{d.last ? ` Set by ${d.last.person_name} on ${formatUtc(d.last.since)}${d.last.until ? `, until ${formatUtc(d.last.until)}` : ""}.` : ""}{d.ended ? " The time for routine pieces is over: a person decides again." : ""}</p>
            {d.may_change ? (
              <form className="stack" onSubmit={submit} aria-label="Change the check by AI agents" data-testid="review-mode-form">
                <fieldset className="fieldset"><legend>Change it</legend>
                  {(["OFF", "REVIEW", "ROUTINE"] as const).filter((m) => m !== d.mode).map((m) => <label key={m} className="check-row"><input type="radio" name={`${id}-m`} checked={f.mode === m} onChange={() => setF({ ...f, mode: m, accept: false })} data-testid={`review-mode-${m}`} /> <span>{MODE[m][0]}</span></label>)}
                </fieldset>
                {f.mode ? (
                  <>
                    <div className="field"><label htmlFor={`${id}-n`}>Your first and last name</label><input id={`${id}-n`} className="input" autoComplete="name" maxLength={120} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} data-testid="review-mode-name" /></div>
                    <label className="check-row"><input type="checkbox" checked={f.accept} onChange={(e) => setF({ ...f, accept: e.target.checked })} data-testid="review-mode-accept" /> <span>{d.statements[MODE[f.mode][1]]}</span></label>
                    <span className="btn-row"><button type="submit" className="btn btn-primary" disabled={!ready || a.busy} data-testid="review-mode-submit">{a.busy ? "Recording…" : "Change it in my name"}</button></span>
                  </>
                ) : null}
              </form>
            ) : null}
            <ActionStatus a={a} testId="review-mode" />
          </>
        )}
      </SectionGate>
    </Card>
  );
}
