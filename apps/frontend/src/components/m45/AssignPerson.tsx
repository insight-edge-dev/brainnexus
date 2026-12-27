"use client";

/**
 * Who has this piece of work, until when, and giving it to somebody (Mission 45): a decision, an incident, an alert, a held
 * piece or a task. The person who has it answers here: seen, done, or back with a reason. An assignment gives no right.
 */
import { useCallback, useId, useState } from "react";
import type { AssignIn, AssignmentView, WorkAssignment } from "../../contracts/generated";
import { useSandbox } from "../../lib/use-sandbox";
import { localText, momentOf, workApi } from "../../lib/work-client";
import { ActionError, ActionStatus, ReasonDialog, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { useShellStatus } from "../shell/ShellStatus";
import { ConfirmDialog } from "../ui/ConfirmDialog";

export const personText = (a: Pick<WorkAssignment, "assignee_name" | "assignee" | "due_at" | "accepted_at"> | null): string =>
  a ? `${a.assignee_name ?? a.assignee}${a.due_at ? ` until ${localText(a.due_at)}` : ""}${a.accepted_at ? "" : " (not seen yet)"}` : "Nobody";

export function AssignPerson({ kind, refId, tenant, mayGive = true, onChange }: { kind: AssignIn["kind"]; refId: string; tenant: string | null; mayGive?: boolean; onChange?: () => void }) {
  const load = useCallback(() => workApi.who(kind, refId, tenant), [kind, refId, tenant]);
  const who = useSandbox<AssignmentView>("connected-sandbox", load);
  const me = useShellStatus().portal.data?.actor_id ?? null;
  const a = useAction();
  const [give, setGive] = useState(false);
  const [answer, setAnswer] = useState<"done" | "return" | null>(null);
  const after = (msg: string) => {
    setGive(false);
    setAnswer(null);
    who.refresh();
    onChange?.();
    return msg;
  };
  if (who.state.error?.status === 403) return <p className="small muted" style={{ margin: 0 }} data-testid="assign-not-you">Only a person of the team gives this to somebody. This sign-in cannot do it.</p>;
  return (
    <div className="stack" data-testid="assign" data-kind={kind} style={{ gap: "0.5rem" }}>
      <SectionGate state={who.state} retry={who.retry} what="Who has this" testId="assign-state" rows={1}>
        {(d) => {
          const c = d.current;
          const mine = !!c && c.assignee === me;
          return (
            <>
              <p style={{ margin: 0 }} data-testid="assign-current" data-assignee={c?.assignee ?? ""}>
                <strong>{c ? (c.assignee_name ?? c.assignee) : "Nobody has this yet."}</strong>
                {c ? ` · ${c.due_at ? `until ${localText(c.due_at)}` : "no time limit"} · ${c.accepted_at ? `accepted ${localText(c.accepted_at)}` : "not seen yet"}` : ""}
                {c?.note ? <span className="small muted" style={{ display: "block" }}>{c.note}</span> : null}
              </p>
              <span className="btn-row">
                {mine && c && !c.accepted_at ? (
                  <button type="button" className="btn btn-sm btn-primary" disabled={a.busy} data-testid="assign-accept" onClick={() => void a.run(async () => (await workApi.answer({ kind, ref: refId, assignment_id: c.assignment_id, answer: "accept" }, tenant), after("Recorded that you take care of it.")))}>
                    I take care of it
                  </button>
                ) : null}
                {mine ? (
                  <>
                    <button type="button" className="btn btn-sm" disabled={a.busy} data-testid="assign-done" onClick={() => (a.reset(), setAnswer("done"))}>Done…</button>
                    <button type="button" className="btn btn-sm" disabled={a.busy} data-testid="assign-return" onClick={() => (a.reset(), setAnswer("return"))}>Give it back…</button>
                  </>
                ) : null}
                {mayGive ? (
                  <button type="button" className="btn btn-sm" disabled={a.busy || d.people.length === 0} data-testid="assign-open" onClick={() => (a.reset(), setGive(true))}>
                    {c ? "Give it to somebody else…" : "Give it to a person…"}
                  </button>
                ) : null}
              </span>
              {mayGive && d.people.length === 0 ? <span className="small muted">No active person of the team has the role that is needed for this.</span> : null}
              {d.history.length ? (
                <details className="small">
                  <summary>Earlier ({d.history.length})</summary>
                  <ul>
                    {d.history.map((h) => (
                      <li key={h.assignment_id}>
                        {h.assignee_name ?? h.assignee}, {localText(h.assigned_at)} to {localText(h.ended_at)}: {h.outcome === "done" ? "done" : h.outcome === "returned" ? "given back" : "given to somebody else"}
                        {h.end_reason ? `. ${h.end_reason}` : ""}
                      </li>
                    ))}
                  </ul>
                </details>
              ) : null}
              {give ? <GiveDialog view={d} busy={a.busy} error={a.error} onCancel={() => setGive(false)} onGive={(b) => void a.run(async () => { const r = await workApi.assign({ kind, ref: refId, replaces: c?.assignment_id ?? null, ...b }, tenant); return after(`Given to ${r.current?.assignee_name ?? b.assignee}. They get a notice in the application.`); })} /> : null}
              {answer && c ? (
                <ReasonDialog
                  title={answer === "done" ? "Is this done?" : "Give it back?"}
                  confirmLabel={answer === "done" ? "It is done" : "Give it back"}
                  minLength={5}
                  busy={a.busy}
                  testId="assign-answer-dialog"
                  reasonLabel={answer === "done" ? "What was done (recorded)" : "Why (recorded)"}
                  onCancel={() => setAnswer(null)}
                  onConfirm={(reason) => void a.run(async () => (await workApi.answer({ kind, ref: refId, assignment_id: c.assignment_id, answer, reason }, tenant), after(answer === "done" ? "Recorded as done." : "Given back. Nobody has it now.")))}
                >
                  <p>{answer === "done" ? "This ends your part. It approves, publishes and closes nothing by itself." : "Somebody else has to be found for it."}</p>
                  {a.error ? <ActionError error={a.error} /> : null}
                </ReasonDialog>
              ) : null}
            </>
          );
        }}
      </SectionGate>
      {give || answer ? null : <ActionStatus a={a} testId="assign" />}
    </div>
  );
}

function GiveDialog({ view, busy, error, onGive, onCancel }: { view: AssignmentView; busy: boolean; error: unknown; onGive: (b: { assignee: string; due_at: string | null; note: string | null }) => void; onCancel: () => void }) {
  const ids = { who: useId(), due: useId(), note: useId() };
  const [who, setWho] = useState(view.people.find((x) => x.actor_id !== view.current?.assignee)?.actor_id ?? "");
  const [due, setDue] = useState("");
  const [note, setNote] = useState("");
  return (
    <ConfirmDialog title="Give this to a person" confirmLabel="Give it" busy={busy} confirmDisabled={!who} testId="assign-dialog" onCancel={onCancel} onConfirm={() => who && onGive({ assignee: who, due_at: momentOf(due), note: note.trim() || null })}>
      <div className="field">
        <label htmlFor={ids.who}>Person</label>
        <select id={ids.who} className="select" value={who} onChange={(e) => setWho(e.target.value)} data-testid="assign-who">
          {view.people.map((x) => (
            <option key={x.actor_id} value={x.actor_id}>{x.name}{x.actor_id === view.current?.assignee ? " (has it now)" : ""}</option>
          ))}
        </select>
      </div>
      <div className="field">
        <label htmlFor={ids.due}>Until (optional, your local time)</label>
        <input id={ids.due} className="input" type="datetime-local" value={due} onChange={(e) => setDue(e.target.value)} data-testid="assign-due" />
      </div>
      <div className="field">
        <label htmlFor={ids.note}>Note (optional)</label>
        <input id={ids.note} className="input" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
      </div>
      <p className="small muted">Whoever gets it still needs the right for what has to be done. Nobody decides about their own work.</p>
      {error ? <ActionError error={error} /> : null}
    </ConfirmDialog>
  );
}
