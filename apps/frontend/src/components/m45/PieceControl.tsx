"use client";

/**
 * One piece in the hands of one named person (Mission 45): take it over, change its words as a new version, pass it on, hand
 * it back. While a person has it the automation and every decision wait; the number of the takeover keeps an old page from
 * writing. A changed piece is a new version with its own quality check and its own approval by somebody else.
 */
import { useCallback, useEffect, useId, useState } from "react";
import type { EvidenceIn, PieceControlOut, PieceEvent } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { localText, workApi } from "../../lib/work-client";
import { ActionError, ActionStatus, ReasonDialog, RoleNote, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Notice } from "../ui/primitives";

const said = (e: PieceEvent): string => {
  const why = e.reason ? `: ${e.reason}` : "";
  if (e.event === "taken") return `${e.actor_name} took over the piece${why}`;
  if (e.event === "edited") return `${e.actor_name} changed the words (new version)${why}`;
  if (e.event === "reassigned") return `${e.actor_name} passed it on to ${e.to_name ?? "somebody"}${why}`;
  if (e.event === "evidence_added") return `${e.actor_name} added evidence, “${String(e.detail.source ?? "")}”${why}`;
  return `${e.actor_name} handed it back${why}`;
};

/** `stamp`: changes when the page has read the piece again, so that both show the same moment. */
export function PieceControl({ mode, contentId, tenant, stamp, onChange }: { mode: ApiMode; contentId: string; tenant: string | null; stamp: string; onChange: () => void }) {
  const load = useCallback(() => workApi.piece(contentId, tenant), [contentId, tenant]);
  const piece = useSandbox<PieceControlOut>(mode, load);
  const { refresh } = piece;
  useEffect(() => refresh(), [stamp, refresh]);
  const a = useAction();
  const [dialog, setDialog] = useState<"take" | "edit" | "evidence" | "pass" | "back" | null>(null);
  const open = (d: typeof dialog) => (a.reset(), setDialog(d));
  const close = () => setDialog(null);
  const after = (msg: string) => {
    setDialog(null);
    refresh();
    onChange();
    return msg;
  };
  return (
    <section className="card" aria-labelledby="piece-control-h" data-testid="piece-control">
      <div className="card-head">
        <h2 id="piece-control-h">Work on it yourself</h2>
      </div>
      <div className="card-body stack">
        {dialog ? null : <ActionStatus a={a} testId="piece" />}
        <SectionGate state={piece.state} retry={piece.retry} what="Who works on this" testId="piece-state" rows={1}>
          {(d) => (
            <>
              <div data-testid="piece-holder" data-active={d.active} data-mine={d.mine}>
                {d.active ? (
                  <Notice tone={d.mine ? "info" : "warn"} icon="user">
                    <strong>{d.mine ? "You have this piece" : `${d.holder_name} has this piece`}</strong> since {localText(d.since)}: {(d.reason ?? "").replace(/[.\s]+$/, "")}. The automation and every decision about it wait.
                    {d.edited ? " The words were changed." : ""}
                  </Notice>
                ) : (
                  <p className="small" style={{ margin: 0 }}>Nobody has taken over this piece. Take it over to change its words; the automation waits until you hand it back.</p>
                )}
              </div>
              {!d.active ? <Step label="Take over this piece…" state={d.actions.take} testId="piece-take" onClick={() => open("take")} busy={a.busy} /> : null}
              {d.active && d.unclear ? (
                <Notice tone="warn"><span data-testid="piece-unclear">{d.unclear.text}{d.unclear.providers ? ` (${d.unclear.providers.join(", ")}, since ${localText(d.unclear.since)})` : ""}</span></Notice>
              ) : null}
              {d.active ? (
                <>
                  <Step label="Change the words…" state={d.actions.edit} testId="piece-edit" onClick={() => open("edit")} busy={a.busy} primary />
                  <Step label="Add evidence…" state={d.actions.evidence} testId="piece-evidence" onClick={() => open("evidence")} busy={a.busy} />
                  <Step label="Pass it on…" state={d.actions.reassign} testId="piece-pass" onClick={() => open("pass")} busy={a.busy} />
                  <Step label="Hand it back…" state={d.actions.hand_back} testId="piece-back" onClick={() => open("back")} busy={a.busy} />
                </>
              ) : null}
              {d.events.length ? (
                <details className="small" data-testid="piece-events">
                  <summary>What happened ({d.events.length})</summary>
                  <ol reversed style={{ margin: "0.4rem 0 0", paddingLeft: "1.2rem" }}>
                    {d.events.map((e) => (
                      <li key={`${e.at}-${e.event}`}>
                        {localText(e.at)} · {said(e)}
                        {typeof e.detail.url === "string" ? <> <a href={e.detail.url} target="_blank" rel="noopener noreferrer nofollow">Open the source</a></> : null}
                      </li>
                    ))}
                  </ol>
                </details>
              ) : null}
              {dialog === "take" ? (
                <ReasonDialog title="Take over this piece?" confirmLabel="Take it over" minLength={5} busy={a.busy} testId="piece-take-dialog" onCancel={close} onConfirm={(reason) => void a.run(async () => (await workApi.take(contentId, { expected_version: d.version, reason }), after("You have the piece now. Nothing else works on it.")))}>
                  <p>The automation stops after the step it is in, and an open or given approval no longer counts. You can change the words, pass the piece on or hand it back.</p>
                  {a.error ? <ActionError error={a.error} /> : null}
                </ReasonDialog>
              ) : null}
              {dialog === "edit" ? (
                <EditDialog d={d} busy={a.busy} error={a.error} onCancel={close} onSave={(b) => void a.run(async () => { const r = await workApi.edit(contentId, { fence: d.fence, expected_version: d.version, ...b }); return after(`Saved as version ${r.version}. The earlier version stays. Hand the piece back when you are finished; then another person decides about it.`); })} />
              ) : null}
              {dialog === "evidence" ? <EvidenceDialog fence={d.fence} busy={a.busy} error={a.error} onCancel={close} onAdd={(b) => void a.run(async () => (await workApi.addEvidence(contentId, b), after("Added. Whoever decides about this piece sees it.")))} /> : null}
              {dialog === "pass" ? <PassDialog d={d} busy={a.busy} error={a.error} onCancel={close} onPass={(to, reason) => void a.run(async () => { const r = await workApi.passOn(contentId, { fence: d.fence, to, reason }); return after(`${r.holder_name} has the piece now.`); })} /> : null}
              {dialog === "back" ? <BackDialog d={d} busy={a.busy} error={a.error} onCancel={close} onBack={(outcome, note) => void a.run(async () => (await workApi.handBack(contentId, { fence: d.fence, outcome, note }), after(outcome === "stop" ? "Handed back. The work on this piece has ended." : d.edited ? "Handed back. The new version waits for the decision of another person." : "Handed back. The work goes on from where it was.")))} /> : null}
            </>
          )}
        </SectionGate>
      </div>
    </section>
  );
}

function Step({ label, state, testId, onClick, busy, primary = false }: { label: string; state: { allowed: boolean; reason: string | null }; testId: string; onClick: () => void; busy: boolean; primary?: boolean }) {
  return (
    <div>
      <button type="button" className={`btn${primary ? " btn-primary" : ""}`} style={{ width: "100%" }} disabled={!state.allowed || busy} onClick={onClick} data-testid={testId}>
        {label}
      </button>
      {state.allowed ? null : <RoleNote reason={state.reason} testId={`${testId}-reason`} />}
    </div>
  );
}

function EditDialog({ d, busy, error, onSave, onCancel }: { d: PieceControlOut; busy: boolean; error: unknown; onSave: (b: { title: string; text: string; call_to_action: string; note: string | null }) => void; onCancel: () => void }) {
  const ids = { title: useId(), text: useId(), cta: useId(), note: useId() };
  const [title, setTitle] = useState(d.words?.title ?? "");
  const [text, setText] = useState(d.words?.text ?? "");
  const [cta, setCta] = useState(d.words?.call_to_action ?? "");
  const [note, setNote] = useState("");
  const ok = title.trim().length >= 3 && title.length <= d.limits.title && text.trim() !== "" && text.length <= d.limits.text && cta.length <= d.limits.call_to_action;
  return (
    <ConfirmDialog title="Change the words" confirmLabel="Save as a new version" busy={busy} confirmDisabled={!ok} testId="piece-edit-dialog" onCancel={onCancel} onConfirm={() => ok && onSave({ title: title.trim(), text: text.trim(), call_to_action: cta.trim(), note: note.trim() || null })}>
      <p className="small">Pictures, video and voice stay as they are. If they say something else than the new words, stop the piece and ask for a new one.</p>
      <div className="field">
        <label htmlFor={ids.title}>Title ({title.length} of {d.limits.title})</label>
        <input id={ids.title} className="input" value={title} maxLength={d.limits.title} onChange={(e) => setTitle(e.target.value)} data-testid="piece-title" />
      </div>
      <div className="field">
        <label htmlFor={ids.text}>Text ({text.length} of {d.limits.text})</label>
        <textarea id={ids.text} className="textarea" style={{ minHeight: 180 }} value={text} maxLength={d.limits.text} onChange={(e) => setText(e.target.value)} data-testid="piece-text" />
      </div>
      <div className="field">
        <label htmlFor={ids.cta}>Call to action ({cta.length} of {d.limits.call_to_action})</label>
        <input id={ids.cta} className="input" value={cta} maxLength={d.limits.call_to_action} onChange={(e) => setCta(e.target.value)} data-testid="piece-cta" />
      </div>
      <div className="field">
        <label htmlFor={ids.note}>Note for the reviewer (optional)</label>
        <input id={ids.note} className="input" value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
      </div>
      {error ? <ActionError error={error} testId="piece-edit-error" /> : null}
    </ConfirmDialog>
  );
}

function EvidenceDialog({ fence, busy, error, onAdd, onCancel }: { fence: number; busy: boolean; error: unknown; onAdd: (b: EvidenceIn) => void; onCancel: () => void }) {
  const id = useId();
  const [source, setSource] = useState("");
  const [url, setUrl] = useState("");
  const [note, setNote] = useState("");
  const link = url.trim();
  const ok = source.trim().length >= 3 && (link === "" || /^https:\/\/[^\s/@]+(\/\S*)?$/.test(link));
  return (
    <ConfirmDialog title="Add evidence" confirmLabel="Add it" busy={busy} confirmDisabled={!ok} testId="piece-evidence-dialog" onCancel={onCancel} onConfirm={() => ok && onAdd({ fence, source: source.trim(), url: link || null, note: note.trim() || null })}>
      <p className="small">It is shown to the person who decides. The words of the piece do not change by it, and the system does not check it.</p>
      <div className="field">
        <label htmlFor={`${id}-s`}>What it is and who says it</label>
        <input id={`${id}-s`} className="input" value={source} maxLength={200} onChange={(e) => setSource(e.target.value)} data-testid="piece-evidence-source" />
      </div>
      <div className="field">
        <label htmlFor={`${id}-u`}>Address, starting with https:// (optional)</label>
        <input id={`${id}-u`} className="input" type="url" value={url} maxLength={500} onChange={(e) => setUrl(e.target.value)} data-testid="piece-evidence-url" />
      </div>
      <div className="field">
        <label htmlFor={`${id}-n`}>What it shows (optional)</label>
        <input id={`${id}-n`} className="input" value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
      </div>
      {error ? <ActionError error={error} /> : null}
    </ConfirmDialog>
  );
}

function PassDialog({ d, busy, error, onPass, onCancel }: { d: PieceControlOut; busy: boolean; error: unknown; onPass: (to: string, reason: string) => void; onCancel: () => void }) {
  const id = useId();
  const [to, setTo] = useState(d.people[0]?.actor_id ?? "");
  return (
    <ReasonDialog title="Pass this piece on" confirmLabel="Pass it on" minLength={5} busy={busy} confirmDisabled={!to} testId="piece-pass-dialog" onCancel={onCancel} onConfirm={(reason) => onPass(to, reason)}>
      {d.people.length ? (
        <div className="field">
          <label htmlFor={id}>To</label>
          <select id={id} className="select" value={to} onChange={(e) => setTo(e.target.value)} data-testid="piece-pass-to">
            {d.people.map((x) => (
              <option key={x.actor_id} value={x.actor_id}>{x.name}</option>
            ))}
          </select>
        </div>
      ) : (
        <p>No other person of the team may take over content. An administrator can change that under People &amp; Access.</p>
      )}
      {error ? <ActionError error={error} /> : null}
    </ReasonDialog>
  );
}

function BackDialog({ d, busy, error, onBack, onCancel }: { d: PieceControlOut; busy: boolean; error: unknown; onBack: (outcome: "go_on" | "stop", note: string) => void; onCancel: () => void }) {
  const [outcome, setOutcome] = useState<"go_on" | "stop" | null>(d.unclear ? null : "go_on");
  return (
    <ReasonDialog title="Hand this piece back" confirmLabel="Hand it back" tone={outcome === "stop" ? "danger" : "primary"} minLength={5} busy={busy} confirmDisabled={!outcome} testId="piece-back-dialog" reasonLabel="What you saw or did (recorded, the reviewer reads it)" onCancel={onCancel} onConfirm={(note) => outcome && onBack(outcome, note)}>
      <fieldset className="stack" style={{ border: 0, padding: 0, margin: 0, gap: "0.35rem" }}>
        <legend className="small">What happens next?</legend>
        <label className="row small" style={{ gap: "0.4rem" }}>
          <input type="radio" name="piece-outcome" checked={outcome === "go_on"} disabled={!!d.unclear} onChange={() => setOutcome("go_on")} data-testid="piece-go-on" />
          {d.edited ? "The new version goes to another person for the decision" : "The work goes on; what still needs a decision is asked again"}
        </label>
        <label className="row small" style={{ gap: "0.4rem" }}>
          <input type="radio" name="piece-outcome" checked={outcome === "stop"} onChange={() => setOutcome("stop")} data-testid="piece-stop" />
          Stop the work on this piece. It cannot be started again; a new piece can.
        </label>
        {d.unclear ? <p className="small" style={{ margin: 0 }} data-testid="piece-back-unclear">{d.unclear.text}</p> : null}
      </fieldset>
      {error ? <ActionError error={error} /> : null}
    </ReasonDialog>
  );
}
