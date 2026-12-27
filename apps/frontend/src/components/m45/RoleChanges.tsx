"use client";

/**
 * /factory, for an administrator of the platform (Mission 45, TR07-05): retire a role or give its work to another one. The server
 * works out what still depends on it; while anything does, the change waits. A second administrator confirms, any one puts it back.
 */
import { useCallback, useId, useState } from "react";
import type { RoleChange, RoleChangeBoard, RoleChangeEndIn, StillNeeded } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { localText, workApi } from "../../lib/work-client";
import { ActionError, ActionStatus, ReasonDialog, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { useShellStatus } from "../shell/ShellStatus";
import { EmptyState, Notice } from "../ui/primitives";

const STATE: Record<RoleChange["state"], [string, string]> = {
  held: ["badge-warn", "Waits: work still depends on it"],
  ready: ["badge-info", "Waits for a second administrator"],
  retired: ["badge-ok", "In force"],
  taken_back: ["badge-neutral", "Taken back"],
  put_back: ["badge-neutral", "Put back"],
};
const ASK: Record<RoleChangeEndIn["event"], { title: string; button: string; done: string; text: string }> = {
  confirmed: { title: "Retire this role?", button: "Retire it", done: "Retired. It gets no new work.", text: "The server checks once more that nothing depends on it. Any administrator can put it back." },
  taken_back: { title: "Take this change back?", button: "Take it back", done: "Taken back. Nothing changes.", text: "The role stays as it is." },
  put_back: { title: "Put this role back?", button: "Put it back", done: "Put back. The role can be used again.", text: "It gets work again from the next run on." },
};
const title = (c: RoleChange) => (c.successor ? `${c.role}: its work goes to ${c.successor}` : `${c.role}: without another role`);

export function RoleChanges({ mode }: { mode: ApiMode }) {
  const admin = useShellStatus().portal.data?.platform_role === "platform_admin";
  return mode === "connected-sandbox" && admin ? <Board mode={mode} /> : null;
}

function Needs({ items, testId }: { items: StillNeeded[]; testId: string }) {
  if (!items.length) return <p className="small" data-testid={testId} data-free="true" style={{ margin: 0 }}>Nothing depends on this role now.</p>;
  const first = (w: string[]) => `${w.slice(0, 5).join(", ")}${w.length > 5 ? ` and ${w.length - 5} more` : ""}`;
  return (
    <div data-testid={testId} data-free="false">
      <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>
        {items.map((x, i) => <li key={i} style={{ overflowWrap: "anywhere" }}>{x.kind === "misfit" ? x.text : `${x.count} ${x.text}`}{x.which.length ? `: ${first(x.which)}` : ""}</li>)}
      </ul>
      <p className="small muted" style={{ margin: "0.35rem 0 0" }}>
        {items.some((x) => x.moved_by === "release") ? "Steps and abilities move with a new version of the program. " : ""}
        {items.some((x) => x.kind === "runs") ? "Runs that began are finished first. " : ""}
        {items.some((x) => x.kind === "trials") ? "The client's team ends the open trials." : ""}
      </p>
    </div>
  );
}

function Board({ mode }: { mode: ApiMode }) {
  const load = useCallback(() => workApi.roleChanges(null, null), []);
  const board = useSandbox<RoleChangeBoard>(mode, load);
  usePoll(board.poll, 60_000, !!board.state.data);
  const a = useAction();
  const [asking, setAsking] = useState(false);
  const [ending, setEnding] = useState<{ c: RoleChange; event: RoleChangeEndIn["event"] } | null>(null);
  const end = (c: RoleChange, event: RoleChangeEndIn["event"]) => () => (a.reset(), setEnding({ c, event }));
  return (
    <section className="card" aria-labelledby="role-changes-h" data-testid="role-changes" style={{ marginTop: "1rem" }}>
      <div className="card-head">
        <div><h2 id="role-changes-h">Retire a role</h2><p>For the whole platform, not for one client. A role stays while anything depends on it.</p></div>
        <button type="button" className="btn btn-sm" disabled={a.busy || !board.state.data} onClick={() => (a.reset(), setAsking(true))} data-testid="role-ask">Check a role…</button>
      </div>
      <ActionStatus a={a} testId="role-changes" />
      <SectionGate state={board.state} retry={board.retry} what="The changes of roles" testId="role-changes-state">
        {(d) => (
          <>
            {board.lost ? <Notice tone="warn">No connection. This list is old.</Notice> : null}
            {d.changes.length === 0 ? <EmptyState title="No role was retired" testId="role-changes-empty" /> : (
              <ul className="list">
                {d.changes.map((c) => (
                  <li key={c.change_id} className="list-row" data-testid="role-change" data-state={c.state} style={{ flexWrap: "wrap", alignItems: "flex-start" }}>
                    <span className={`badge ${STATE[c.state][0]}`}>{STATE[c.state][1]}</span>
                    <span className="grow stack" style={{ minWidth: 220, gap: "0.35rem" }}>
                      <span className="list-title" style={{ whiteSpace: "normal" }}>{title(c)}</span>
                      <span className="list-sub" style={{ whiteSpace: "normal", overflowWrap: "anywhere" }}>
                        Asked by {c.asked_by}, {localText(c.asked_at)}: {c.reason}
                        {c.confirmed_by ? ` · Confirmed by ${c.confirmed_by}, ${localText(c.confirmed_at)}: ${c.confirmed_because}` : ""}
                        {c.ended_by ? ` · ${STATE[c.state][1]} by ${c.ended_by}, ${localText(c.ended_at)}: ${c.ended_because}` : ""}
                      </span>
                      {c.state === "held" || c.state === "ready" ? <Needs items={c.still_needed} testId="role-needs" /> : null}
                      {c.state === "retired" && c.still_needed.length ? <Notice tone="warn">Something gives this role work again. New work for it is refused. Put it back, or move that work.</Notice> : null}
                    </span>
                    <span className="btn-row">
                      {c.state === "ready" ? (c.asked_by_me ? <span className="reason">Another administrator confirms it.</span> : <button type="button" className="btn btn-sm btn-primary" disabled={a.busy} onClick={end(c, "confirmed")} data-testid="role-confirm">Retire it…</button>) : null}
                      {c.state === "held" || c.state === "ready" ? <button type="button" className="btn btn-sm" disabled={a.busy} onClick={end(c, "taken_back")} data-testid="role-take-back">Take it back…</button> : null}
                      {c.state === "retired" ? <button type="button" className="btn btn-sm" disabled={a.busy} onClick={end(c, "put_back")} data-testid="role-put-back">Put it back…</button> : null}
                    </span>
                  </li>
                ))}
              </ul>
            )}
            {asking ? <AskDialog mode={mode} roles={d.roles} busy={a.busy} error={a.error} onCancel={() => setAsking(false)} onSend={(b) => void a.run(async () => { await workApi.changeRole(b); setAsking(false); board.refresh(); return "Asked. Nothing changes before a second administrator confirms it."; })} /> : null}
          </>
        )}
      </SectionGate>
      {ending ? (
        <ReasonDialog title={ASK[ending.event].title} confirmLabel={ASK[ending.event].button} minLength={10} busy={a.busy} testId="role-end-dialog" onCancel={() => setEnding(null)} onConfirm={(note) => void a.run(async () => { await workApi.endRoleChange(ending.c.change_id, { event: ending.event, note }); setEnding(null); board.refresh(); return ASK[ending.event].done; })}>
          <p><strong>{title(ending.c)}.</strong> {ASK[ending.event].text}</p>
          {a.error ? <ActionError error={a.error} /> : null}
        </ReasonDialog>
      ) : null}
    </section>
  );
}

function AskDialog({ mode, roles, busy, error, onSend, onCancel }: { mode: ApiMode; roles: RoleChangeBoard["roles"]; busy: boolean; error: unknown; onSend: (b: { role_id: string; successor_id: string | null; reason: string }) => void; onCancel: () => void }) {
  const ids = { role: useId(), to: useId() };
  const [role, setRole] = useState("");
  const [to, setTo] = useState("");
  const load = useCallback(() => (role ? workApi.roleChanges(role, to || null) : Promise.resolve(null)), [role, to]);
  const look = useSandbox<RoleChangeBoard | null>(mode, load);
  const free = roles.filter((r) => !r.retired);
  return (
    <ReasonDialog title="Retire a role" confirmLabel="Ask for it" minLength={10} busy={busy} confirmDisabled={!role} testId="role-ask-dialog" onCancel={onCancel} onConfirm={(reason) => onSend({ role_id: role, successor_id: to || null, reason })}>
      <div className="field"><label htmlFor={ids.role}>Role</label>
        <select id={ids.role} className="select" value={role} onChange={(e) => (setRole(e.target.value), setTo(""))} data-testid="role-pick"><option value="">Choose a role</option>{free.map((r) => <option key={r.role_id} value={r.role_id}>{r.name}</option>)}</select>
      </div>
      <div className="field"><label htmlFor={ids.to}>Which role takes its work (optional)</label>
        <select id={ids.to} className="select" value={to} disabled={!role} onChange={(e) => setTo(e.target.value)} data-testid="role-pick-successor"><option value="">No other role</option>{free.filter((r) => r.role_id !== role).map((r) => <option key={r.role_id} value={r.role_id}>{r.name}</option>)}</select>
      </div>
      {role ? <SectionGate state={look.state} retry={look.retry} what="What depends on this role" testId="role-look">{(d) => (d?.looked_at ? <Needs items={d.looked_at.still_needed} testId="role-look-needs" /> : null)}</SectionGate> : null}
      {error ? <ActionError error={error} /> : null}
    </ReasonDialog>
  );
}
