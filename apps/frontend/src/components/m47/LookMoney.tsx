"use client";

/** What the platform itself pays when the agents look at a version: a named Super Admin allows it until somebody ends it. The server keeps the limits. */
import { useId, useState, type FormEvent } from "react";
import type { ReleaseReviewMoney } from "../../contracts/generated";
import { aiGovernanceApi } from "../../lib/ai-governance-client";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { microOf, usdOf } from "../../lib/spending-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { CodeField } from "../m45/parts";
import { Card } from "../m45/GuardianFrame";

const STATE = { allowed: ["ok", "Allowed"], missing: ["idle", "Nobody allowed it"], ended: ["idle", "Ended"], waits: ["warn", "Waits"] } as const;

export function LookMoney({ mode }: { mode: ApiMode }) {
  const s = useSandbox<ReleaseReviewMoney>(mode, aiGovernanceApi.money);
  const a = useAction();
  const [form, setForm] = useState<"allow" | "end" | null>(null);
  const send = (what: () => Promise<unknown>, said: string) => void a.run(async () => { await what(); setForm(null); s.refresh(); return said; });
  const open = (x: "allow" | "end") => (a.reset(), setForm(form === x ? null : x));
  return (
    <Card id="look-money" title="Money for these looks" sub="A version belongs to no client, so the platform pays. Without this, no real agent looks and people check alone.">
      <ActionStatus a={a} testId="look-money" />
      <SectionGate state={s.state} retry={s.retry} what="The money" testId="look-money-state">
        {(d) => (
          <>
            <p className="small" style={{ margin: 0 }} data-testid="look-money-now" data-state={d.state}>
              <span className={`badge badge-${STATE[d.state][0]}`}>{STATE[d.state][1]}</span>{" "}
              {d.month_microcredits !== null ? `${usdOf(d.month_microcredits)} a month, at most ${usdOf(d.release_microcredits)} for one version. Used or set aside this month: ${usdOf(d.used_microcredits)}.` : ""}
              {d.person_name && d.month_microcredits !== null ? ` Allowed by ${d.person_name}, ${formatUtc(d.since)}.` : ""}
              {d.state === "waits" ? " The money of this month is used up, or the prices have changed." : ""}
            </p>
            {d.closed_because ? <p className="small" style={{ margin: 0 }} data-testid="look-money-closed">Nothing is ordered on this installation now: {d.closed_because}.</p> : null}
            <span className="btn-row">
              <button type="button" className="btn btn-sm" aria-expanded={form === "allow"} onClick={() => open("allow")} data-testid="look-money-allow">{d.month_microcredits !== null ? "Change…" : "Allow…"}</button>
              {d.state === "allowed" || d.state === "waits" ? <button type="button" className="btn btn-sm" aria-expanded={form === "end"} onClick={() => open("end")} data-testid="look-money-end">End…</button> : null}
            </span>
            {form === "allow" ? <Allow d={d} busy={a.busy} onSend={(b) => send(() => aiGovernanceApi.allowMoney(b), "Recorded in your name.")} /> : null}
            {form === "end" ? <End busy={a.busy} onSend={(reason) => send(() => aiGovernanceApi.endMoney({ reason }), "Ended. Nothing more is ordered for these looks.")} /> : null}
          </>
        )}
      </SectionGate>
    </Card>
  );
}

function Allow({ d, busy, onSend }: { d: ReleaseReviewMoney; busy: boolean; onSend: (b: Parameters<typeof aiGovernanceApi.allowMoney>[0]) => void }) {
  const id = useId();
  const [f, setF] = useState({ month: "", one: "", name: "", reason: "", code: "" });
  const month = microOf(f.month), one = microOf(f.one);
  const tooMuch = one !== null && one > d.most_microcredits, wrong = month !== null && one !== null && one > month;
  const ready = month !== null && one !== null && !tooMuch && !wrong && f.name.trim().includes(" ") && f.reason.trim().length >= 3 && (!d.code_needed || f.code.trim().length >= 12);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (ready) onSend({ month_microcredits: month, release_microcredits: one, full_name: f.name.trim(), reason: f.reason.trim(), code: d.code_needed ? f.code.trim() : null });
  };
  const field = (k: "month" | "one" | "name" | "reason", label: string, more: object = {}) => (
    <div className="field"><label htmlFor={`${id}-${k}`}>{label}</label><input id={`${id}-${k}`} className="input" value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} data-testid={`look-money-${k}`} {...more} /></div>
  );
  return (
    <form className="stack" onSubmit={submit} aria-label="Allow money for these looks" data-testid="look-money-form">
      <div className="form-grid">
        {field("month", "US dollars a month", { inputMode: "decimal", maxLength: 9 })}
        {field("one", `US dollars for one version, at most ${usdOf(d.most_microcredits).replace("USD ", "")}`, { inputMode: "decimal", maxLength: 9, "aria-invalid": tooMuch || wrong, "aria-describedby": `${id}-w` })}
        {field("name", "Your first and last name", { autoComplete: "name", maxLength: 120 })}
        {field("reason", "Why", { maxLength: 300 })}
      </div>
      <p id={`${id}-w`} className="small" style={{ margin: 0 }} role="status">{tooMuch ? `One version may cost at most ${usdOf(d.most_microcredits)}.` : wrong ? "One version cannot cost more than the month." : ""}</p>
      {d.code_needed && d.command ? <CodeField command={d.command} name={f.name} value={f.code} onChange={(code) => setF({ ...f, code })} testId="look-money-code" /> : null}
      <p className="small muted" style={{ margin: 0 }}>It counts until somebody ends it. It never raises a limit of the installation, and the agents still decide nothing.</p>
      <span><button type="submit" className="btn btn-primary" disabled={!ready || busy} data-testid="look-money-submit">{busy ? "Recording…" : "Allow this in my name"}</button></span>
    </form>
  );
}

function End({ busy, onSend }: { busy: boolean; onSend: (reason: string) => void }) {
  const id = useId();
  const [reason, setReason] = useState("");
  return (
    <form className="stack" onSubmit={(e) => { e.preventDefault(); if (reason.trim().length >= 3) onSend(reason.trim()); }} aria-label="End the money for these looks">
      <div className="field"><label htmlFor={id}>Why</label><input id={id} className="input" maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} data-testid="look-money-end-reason" /></div>
      <span><button type="submit" className="btn btn-danger" disabled={reason.trim().length < 3 || busy} data-testid="look-money-end-submit">{busy ? "Ending…" : "End it now"}</button></span>
    </form>
  );
}
