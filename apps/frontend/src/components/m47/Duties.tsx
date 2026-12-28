"use client";

/** Who builds, checks and lets go of the software until somebody ends it. Counts only with part 5 of the amendment; the server decides. */
import { useId, useState, type FormEvent } from "react";
import type { StandingRole, StandingRoleIn, StandingRoleList } from "../../contracts/generated";
import { aiGovernanceApi } from "../../lib/ai-governance-client";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { Card } from "../m45/GuardianFrame";

type Ask = { r: StandingRole; action: StandingRoleIn["action"] };
const WORDS = {
  appoint: ["Appoint", "I appoint this person. The duty counts until somebody ends it."],
  confirm: ["Confirm again", "I looked at this account. The person keeps the duty."],
  withdraw: ["Withdraw", "I end this duty now."],
} as const;
const STATE = { open: ["idle", "Nobody"], active: ["ok", "Active"], suspended: ["warn", "Suspended"] } as const;

export function Duties({ mode }: { mode: ApiMode }) {
  const s = useSandbox<StandingRoleList>(mode, aiGovernanceApi.duties);
  const a = useAction();
  const [ask, setAsk] = useState<Ask | null>(null);
  const send = (b: StandingRoleIn) => void a.run(async () => { await aiGovernanceApi.duty(ask!.r.duty, b); setAsk(null); s.refresh(); return "Recorded in your name."; });
  return (
    <Card id="duties" title="People with a duty" sub="Named once instead of for every version. Each account is checked every 30 days and before each use.">
      {ask ? null : <ActionStatus a={a} testId="duties" />}
      <SectionGate state={s.state} retry={s.retry} what="The duties" testId="duties-state">
        {(d) => (
          <>
            <p className="small" style={{ margin: 0 }} data-testid="duties-count">{d.in_force ? "These people are taken for each new version." : "Prepared, not in use: people are named for each version, as today, until part 5 below is in force."}</p>
            <ul className="list">
              {d.duties.map((r) => (
                <li key={r.duty} className="list-row" data-testid={`duty-${r.duty}`} data-state={r.state} style={{ flexWrap: "wrap" }}>
                  <div className="grow stack" style={{ minWidth: 0, flexBasis: 240, gap: "0.25rem" }}>
                    <div className="list-title" style={{ whiteSpace: "normal" }}>{r.title} <span className={`badge badge-${STATE[r.state][0]}`}>{STATE[r.state][1]}</span></div>
                    {r.person_name ? <div className="list-sub" style={{ whiteSpace: "normal", overflowWrap: "anywhere" }}>{r.person_name} ({r.account}), since {formatUtc(r.since)}. Last checked {formatUtc(r.looked_at)}.</div> : null}
                    {r.why.map((w) => <div key={w} className="small">{w}</div>)}
                  </div>
                  <span className="btn-row">
                    {(r.state === "open" ? ["appoint"] as const : r.state === "suspended" ? ["confirm", "withdraw"] as const : ["withdraw"] as const).map((x) => (
                      <button key={x} type="button" className="btn btn-sm" onClick={() => (a.reset(), setAsk({ r, action: x }))} data-testid={`duty-${x}-${r.duty}`}>{WORDS[x][0]}…</button>
                    ))}
                  </span>
                  {ask?.r.duty === r.duty ? <DutyForm key={ask.action} ask={ask} people={d.people} busy={a.busy} onSend={send} onClose={() => (a.reset(), setAsk(null))}><ActionStatus a={a} testId="duties" /></DutyForm> : null}
                </li>
              ))}
            </ul>
          </>
        )}
      </SectionGate>
    </Card>
  );
}

function DutyForm({ ask, people, busy, onSend, onClose, children }: { ask: Ask; people: string[]; busy: boolean; onSend: (b: StandingRoleIn) => void; onClose: () => void; children: React.ReactNode }) {
  const id = useId();
  const [f, setF] = useState({ account: "", person: "", own: "", accept: false });
  const [title, sentence] = WORDS[ask.action];
  const appoint = ask.action === "appoint";
  const full = (n: string) => n.trim().includes(" ");
  const ready = f.accept && full(f.own) && (!appoint || (!!f.account && full(f.person)));
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (ready) onSend({ action: ask.action, account: appoint ? f.account : null, person_name: appoint ? f.person.trim() : null, own_name: f.own.trim(), accept: true });
  };
  return (
    <form className="stack" style={{ flexBasis: "100%" }} onSubmit={submit} aria-label={`${title}: ${ask.r.title}`} data-testid="duty-form">
      <div className="form-grid">
        {appoint ? (
          <>
            <div className="field"><label htmlFor={`${id}-a`}>Account</label><select id={`${id}-a`} className="select" value={f.account} onChange={(e) => setF({ ...f, account: e.target.value })} data-testid="duty-account"><option value="">Choose…</option>{people.map((p) => <option key={p} value={p}>{p}</option>)}</select></div>
            <div className="field"><label htmlFor={`${id}-p`}>First and last name of this person</label><input id={`${id}-p`} className="input" maxLength={120} value={f.person} onChange={(e) => setF({ ...f, person: e.target.value })} data-testid="duty-person" /></div>
          </>
        ) : null}
        <div className="field"><label htmlFor={`${id}-o`}>Your first and last name</label><input id={`${id}-o`} className="input" autoComplete="name" maxLength={120} value={f.own} onChange={(e) => setF({ ...f, own: e.target.value })} data-testid="duty-own" /></div>
      </div>
      <label className="check-row"><input type="checkbox" checked={f.accept} onChange={(e) => setF({ ...f, accept: e.target.checked })} data-testid="duty-accept" /> <span>{sentence}</span></label>
      <span className="btn-row">
        <button type="submit" className={`btn btn-${ask.action === "withdraw" ? "danger" : "primary"}`} disabled={!ready || busy} data-testid="duty-submit">{busy ? "Recording…" : title}</button>
        <button type="button" className="btn" disabled={busy} onClick={onClose}>Close</button>
      </span>
      {children}
    </form>
  );
}
