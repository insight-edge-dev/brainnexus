"use client";

/**
 * Part of /platform/release (Mission 45): who built a release, who checks it, what they decided, and its trial with one brand.
 * Only the named person sees the buttons of their step; the server checks the same. Nothing here installs or publishes.
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { ClientList, ReleaseGateDecisionIn, ReleaseRecord, ReleaseRecordIn, ReleaseRecordList, StandingRoleList } from "../../contracts/generated";
import { formatUtc, platformLabel } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { platformApi } from "../../lib/multiclient-client";
import { aiGovernanceApi } from "../../lib/ai-governance-client";
import { fileDigest, releaseApi } from "../../lib/release-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError, ActionStatus, ReasonDialog, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { StateTag, type StateName } from "../ui/kit";
import { EmptyState } from "../ui/primitives";
import { Readiness } from "../m47/Readiness";
import { Card } from "./GuardianFrame";

const STATE: Record<ReleaseRecord["state"], [StateName, string]> = {
  open: ["waiting", "Being checked"], canary: ["running", "On trial with one brand"], passed: ["done", "Trial passed"], rolled_back: ["error", "Taken back"], withdrawn: ["archived", "Withdrawn"],
};
const GATE = { T19: "Check on the test server", T47: "Independent check" } as const;
const EVENT: Record<string, string> = {
  recorded: "Recorded", decided: "Decision", canary_started: "Trial started", observed: "Seen on trial", canary_passed: "Trial passed", rolled_back: "Taken back", withdrawn: "Withdrawn",
};
type Step = { r: ReleaseRecord; kind: "T19" | "T47" | "start" | "observe" | "passed" | "rolled_back" | "withdrawn" };
const ASK: Record<Exclude<Step["kind"], "T19" | "T47">, [string, string, string]> = {
  start: ["Start the trial with this one brand?", "Start the trial", "Why now?"],
  observe: ["What was seen on trial?", "Record it", "What did you see?"],
  passed: ["Has the trial passed?", "It passed", "What makes you sure?"],
  rolled_back: ["Take this release back?", "It is taken back", "What went wrong, and what was done?"],
  withdrawn: ["Withdraw this release?", "Withdraw it", "Why?"],
};

export function ReleaseRecords({ mode }: { mode: ApiMode }) {
  const list = useSandbox<ReleaseRecordList>(mode, releaseApi.list);
  const act = useAction();
  const [adding, setAdding] = useState(false);
  const [step, setStep] = useState<Step | null>(null);
  const run = (words: string, send: () => Promise<unknown>) => void act.run(async () => { await send(); setStep(null); setAdding(false); list.refresh(); return words; });
  const open = (s: Step) => (act.reset(), setStep(s));
  return (
    <>
      <ActionStatus a={act} testId="release-record" />
      <Card id="releases" title="Releases and who decides" sub="Three different people: who built it, who checks it on the test server, who checks it independently." actions={<button type="button" className="btn btn-primary" data-testid="release-add" onClick={() => (act.reset(), setAdding(true))}>Name the people…</button>}>
        <SectionGate state={list.state} retry={list.retry} what="The releases" testId="releases-state">
          {(d) => d.items.length ? (
            <ul className="list">
              {d.items.map((r) => <Row key={r.release_id} mode={mode} r={r} me={d.me} busy={act.busy} open={open} />)}
            </ul>
          ) : <EmptyState icon="shield" title="No release recorded">Nothing goes live on a server before three people are named and both checks are passed.</EmptyState>}
        </SectionGate>
      </Card>
      {adding ? <PeopleForm mode={mode} busy={act.busy} error={act.error} onCancel={() => (act.reset(), setAdding(false))} onSend={(b) => run(`Recorded: ${b.name}.`, () => releaseApi.record(b))} /> : null}
      {step && (step.kind === "T19" || step.kind === "T47") ? <DecisionForm key={step.kind} gate={step.kind} name={step.r.name} busy={act.busy} error={act.error} onCancel={() => (act.reset(), setStep(null))} onSend={(b) => run(b.decision === "GO" ? "Your check is recorded as passed." : "Recorded as not passed.", () => releaseApi.decide(step.r.release_id, b))} /> : null}
      {step && step.kind !== "T19" && step.kind !== "T47" ? <StepForm key={step.kind} s={step} busy={act.busy} error={act.error} onCancel={() => (act.reset(), setStep(null))} run={run} /> : null}
    </>
  );
}

function Row({ mode, r, me, busy, open }: { mode: ApiMode; r: ReleaseRecord; me: string; busy: boolean; open: (s: Step) => void }) {
  const [state, word] = STATE[r.state];
  const [report, setReport] = useState(false);
  const last = (g: "T19" | "T47") => r.decisions.find((d) => d.gate === g);
  const button = (kind: Step["kind"], label: string, primary = false, disabled = false) => <button key={kind} type="button" className={`btn btn-sm${primary ? " btn-primary" : ""}`} disabled={busy || disabled} title={disabled ? "The list above says what is missing" : undefined} data-testid={`release-${kind}`} onClick={() => open({ r, kind })}>{label}</button>;
  return (
    <li className="list-row" data-testid="release-row" data-state={r.state} style={{ flexWrap: "wrap", alignItems: "flex-start" }}>
      <div className="grow stack" style={{ minWidth: 0, flexBasis: 260, gap: "0.5rem" }}>
        <div className="list-title" style={{ whiteSpace: "normal" }}>{r.name} <StateTag state={state}>{word}</StateTag></div>
        <div className="list-sub" style={{ whiteSpace: "normal", overflowWrap: "anywhere" }}>Only for {r.scope_tenant} · {r.scope_brand} · {r.scope_property} · {platformLabel(r.platform)}. Until {formatUtc(r.expires_at)}.</div>
        <dl className="kv small">
          <dt>Built by</dt><dd>{r.builder}</dd>
          {(["T19", "T47"] as const).map((g) => {
            const d = last(g);
            return [<dt key={`${g}t`}>{GATE[g]}</dt>, <dd key={g} data-testid={`release-${g}-said`} style={{ overflowWrap: "anywhere" }}>{g === "T19" ? r.qa : r.human}: {d ? `${d.decision === "GO" ? "passed" : "not passed"}, ${formatUtc(d.decided_at)}, ${d.evidence_name}${d.for_this_build ? "" : ". For another build: it does not count here"}` : "not decided"}</dd>];
          })}
        </dl>
        {r.missing.length ? <div className="small" data-testid="release-missing"><strong>Before the trial can start:</strong><ul style={{ margin: "4px 0 0", paddingLeft: "1.1rem" }}>{r.missing.map((m) => <li key={m.code} style={{ overflowWrap: "anywhere" }}>{m.text}{m.href ? <> <Link href={`${m.href}?tenant=${encodeURIComponent(r.scope_tenant)}`}>Open the check</Link></> : null}</li>)}</ul></div> : null}
        {r.state === "open" ? <details className="small" onToggle={(e) => setReport(e.currentTarget.open)} data-testid="release-report"><summary>What is there and what is missing</summary>{report ? <Readiness mode={mode} release={r.release_id} /> : null}</details> : null}
        <details className="small"><summary>What happened</summary><ol>{r.events.map((e, i) => <li key={i} style={{ overflowWrap: "anywhere" }}>{formatUtc(e.at)} · {EVENT[e.event] ?? e.event} by {e.actor}{["what", "evidence", "reason"].map((k) => (typeof e.detail[k] === "string" ? ` · ${e.detail[k]}` : "")).join("")}</li>)}</ol></details>
      </div>
      <div className="row" style={{ gap: "0.35rem", flexWrap: "wrap" }}>
        {r.state === "open" ? [
          me === r.qa ? button("T19", "Decide your check…", true) : null,
          me === r.human ? button("T47", "Decide your check…", true) : null,
          me === r.human ? button("start", "Start the trial…", false, r.missing.length > 0) : null,
          button("withdrawn", "Withdraw…"),
        ] : r.state === "canary" ? [button("observe", "What was seen…"), me === r.qa ? button("passed", "It passed…", true) : null, button("rolled_back", "Taken back…")] : null}
      </div>
    </li>
  );
}

function StepForm({ s, busy, error, onCancel, run }: { s: Step; busy: boolean; error: unknown; onCancel: () => void; run: (words: string, send: () => Promise<unknown>) => void }) {
  const id = useId();
  const [evidence, setEvidence] = useState("");
  const kind = s.kind as keyof typeof ASK;
  const [title, confirm, reasonLabel] = ASK[kind];
  const rid = s.r.release_id;
  const send = (words: string) => {
    if (kind === "start") return run("The trial is started. Record what you see.", () => releaseApi.start(rid, words));
    if (kind === "observe") return run("Recorded.", () => releaseApi.observe(rid, { what: words, evidence: evidence.trim() }));
    return run("Recorded.", () => releaseApi.finish(rid, { result: kind, reason: words }));
  };
  return (
    <ReasonDialog title={title} confirmLabel={confirm} reasonLabel={reasonLabel} minLength={5} busy={busy} tone={kind === "rolled_back" ? "danger" : "primary"} confirmDisabled={kind === "observe" && evidence.trim().length < 5} testId="release-step" onCancel={onCancel} onConfirm={send}>
      {kind === "start" ? <p>From then on the installed build may go live for {s.r.scope_tenant} · {s.r.scope_brand} on {platformLabel(s.r.platform)}, and for nobody else. Every post still needs its own approval.</p> : null}
      {kind === "rolled_back" ? <p>This only records it and shuts the way for this build at once. Install the earlier version with the steps of the deployment guide.</p> : null}
      {kind === "observe" ? <div className="field"><label htmlFor={`${id}-e`}>Where can it be seen? (address, report, receipt)</label><input id={`${id}-e`} className="input" value={evidence} maxLength={500} onChange={(e) => setEvidence(e.target.value)} data-testid="release-evidence" /></div> : null}
      {error ? <ActionError error={error} testId="release-step-error" /> : null}
    </ReasonDialog>
  );
}

function DecisionForm({ gate, name, busy, error, onCancel, onSend }: { gate: "T19" | "T47"; name: string; busy: boolean; error: unknown; onCancel: () => void; onSend: (b: ReleaseGateDecisionIn) => void }) {
  const id = useId();
  const [go, setGo] = useState<ReleaseGateDecisionIn["decision"] | null>(null);
  const [proof, setProof] = useState<{ name: string; sha: string } | null>(null);
  return (
    <ReasonDialog title={`${GATE[gate]}: ${name}`} confirmLabel="Record my decision" reasonLabel="What did you check, and what follows from it?" minLength={5} busy={busy} confirmDisabled={!go || !proof} testId="release-decision" onCancel={onCancel} onConfirm={(intent) => onSend({ gate, decision: go!, evidence_name: proof!.name, evidence_sha256: proof!.sha, intent })}>
      <p>Your decision counts for the build that is installed now. A new build needs a new one.</p>
      <div className="field"><label htmlFor={`${id}-f`}>The report you rely on</label><input id={`${id}-f`} type="file" className="input" data-testid="release-proof" onChange={(e) => { const f = e.target.files?.[0]; setProof(null); if (f) void fileDigest(f).then((sha) => setProof({ name: f.name.slice(0, 300), sha })); }} /><span className="field-hint">{proof ? `Fingerprint ${proof.sha.slice(0, 16)}…` : "Only its name and its fingerprint are stored. The file stays with you; keep it."}</span></div>
      <fieldset className="fieldset">
        <legend>Your decision</legend>
        {([["GO", "Passed"], ["HOLD", "Not passed"]] as const).map(([v, t]) => <label key={v} className="check-row"><input type="radio" name={`${id}-d`} checked={go === v} onChange={() => setGo(v)} data-testid={`release-${v}`} /> {t}</label>)}
      </fieldset>
      {error ? <ActionError error={error} testId="release-decision-error" /> : null}
    </ReasonDialog>
  );
}

function PeopleForm({ mode, busy, error, onCancel, onSend }: { mode: ApiMode; busy: boolean; error: unknown; onCancel: () => void; onSend: (b: ReleaseRecordIn) => void }) {
  const id = useId();
  const load = useCallback(() => platformApi.clients({ limit: 100 }), []);
  const clients = useSandbox<ClientList>(mode, load);
  const standing = useSandbox<StandingRoleList>(mode, aiGovernanceApi.duties).state.data?.in_force === true; // named once: empty takes the person with the duty
  const [v, setV] = useState({ tenant: "", brand: "", property: "", platform: "youtube", builder: "", qa: "", human: "", until: "" });
  const set = (k: keyof typeof v) => (e: { target: { value: string } }) => setV((x) => ({ ...x, [k]: e.target.value }));
  const people = [v.builder, v.qa, v.human].map((x) => x.trim().toLowerCase());
  const same = people.every(Boolean) && new Set(people).size < 3;
  const full = [v.tenant, v.brand, v.property, ...(standing ? [] : people), v.until].every((x) => x.trim());
  const field = (k: "brand" | "property" | "builder" | "qa" | "human", label: string, hint?: string) => <div className="field"><label htmlFor={`${id}-${k}`}>{label}</label><input id={`${id}-${k}`} className="input" value={v[k]} maxLength={128} onChange={set(k)} data-testid={`release-in-${k}`} />{hint ? <span className="field-hint">{hint}</span> : null}</div>;
  return (
    <ReasonDialog title="Name the people of a release" confirmLabel="Record it" reasonLabel="Name of the release" minLength={5} busy={busy} confirmDisabled={!full || same} testId="release-people" onCancel={onCancel} onConfirm={(name) => onSend({ name: name.slice(0, 160), scope_tenant: v.tenant, scope_brand: v.brand.trim(), scope_property: v.property.trim(), platform: v.platform as ReleaseRecordIn["platform"], builder: v.builder.trim() || null, qa: v.qa.trim() || null, human: v.human.trim() || null, expires_at: new Date(`${v.until}T23:59:59Z`).toISOString() })}>
      <SectionGate state={clients.state} retry={clients.retry} what="The clients" testId="release-clients" rows={1}>
        {(d) => <div className="field"><label htmlFor={`${id}-t`}>Client of the trial</label><select id={`${id}-t`} className="select" value={v.tenant} onChange={set("tenant")} data-testid="release-in-tenant"><option value="">Choose…</option>{d.items.map((c) => <option key={c.tenant_id} value={c.tenant_id}>{c.display_name}</option>)}</select></div>}
      </SectionGate>
      {field("brand", "Brand", "Its short name, as on the page of the client.")}
      {field("property", "Property", "The one website or shop the posts belong to.")}
      <div className="field"><label htmlFor={`${id}-pl`}>Platform</label><select id={`${id}-pl`} className="select" value={v.platform} onChange={set("platform")}>{["youtube", "whatsapp", "facebook", "instagram", "linkedin", "x", "telegram"].map((p) => <option key={p} value={p}>{platformLabel(p)}</option>)}</select></div>
      {field("builder", "Who built it", standing ? "Empty: the person who has this duty." : "Sign-in names, so that only this person can decide.")}
      {field("qa", "Who checks it on the test server")}
      {field("human", "Who checks it independently and starts the trial")}
      {same ? <p className="small" role="alert" data-testid="release-same">These must be three different people.</p> : null}
      <div className="field"><label htmlFor={`${id}-u`}>Valid until</label><input id={`${id}-u`} type="date" className="input" value={v.until} onChange={set("until")} data-testid="release-in-until" /></div>
      {error ? <ActionError error={error} testId="release-people-error" /> : null}
    </ReasonDialog>
  );
}
