"use client";

/**
 * Mission 47 (PROPOSED ADR-0080): the founder, the integration lead and an independent person accept a change of the specification, part by part.
 * The file stays on the computer of the person: only its digest is sent. The backend decides everything; nothing here opens a part.
 */
import { useId, useState, type FormEvent } from "react";
import type { AmendmentPart, AmendmentState } from "../../contracts/generated";
import { amendmentApi } from "../../lib/amendment-client";
import { formatUtc } from "../../lib/format";
import { fileDigest } from "../../lib/release-client";
import { ActionStatus, ReasonDialog, useAction } from "../m37/common";
import { Notice } from "../ui/primitives";

const ROLE = { L00: "Integration lead", L06: "Independent person" } as const;
const fullName = (n: string) => n.trim().includes(" ");
const short = (sha: string) => `${sha.slice(0, 12)}…`;

export function Amendment({ d, onChange }: { d: AmendmentState; onChange: () => void }) {
  const a = useAction();
  const [ending, setEnding] = useState<AmendmentPart | "all" | null>(null);
  const [name, setName] = useState(""); // typed once, and the file chosen once, for every form of this person
  const [sha, setSha] = useState<string | null>(null);
  const once = { sha, setSha, name, setName };
  const id = useId();
  const count = d.parts.filter((p) => p.in_force).length;
  const withdraw = async (reason: string) => {
    if (await a.run(async () => {
      await amendmentApi.withdraw({ part: ending === "all" || !ending ? null : ending.part, reason, person_name: name.trim() });
      onChange();
      return "Withdrawn. From now on people decide again.";
    })) setEnding(null);
  };
  return (
    <section className="card" aria-labelledby={`${id}-h`} data-testid="amendment">
      <div className="card-head">
        <div>
          <h2 id={`${id}-h`}>Changes of the specification</h2>
          <p>Each part counts only when the founder accepted it, two named people reviewed the same file, and its evidence is recorded. Until then people decide as today.</p>
        </div>
        <span className={`badge badge-${count ? "ok" : "warn"}`} data-testid="amendment-count">{count ? `${count} of ${d.parts.length} in force` : "Nothing in force"}</span>
      </div>
      <div className="card-body stack">
        {d.decision ? <Decision d={d} /> : <p style={{ margin: 0 }} data-testid="amendment-none">The founder has not decided yet.</p>}
        {d.parts.map((p) => <Part key={p.part} p={p} d={d} name={name} setName={setName} onChange={onChange} onEnd={() => (a.reset(), setEnding(p))} />)}
        {d.may_review.map((role) => <Review key={role} role={role} d={d} once={once} onDone={onChange} />)}
        {d.may_decide ? <Decide key={d.decision?.seq ?? 0} d={d} once={once} onDone={onChange} /> : null}
        {d.may_withdraw ? <span className="btn-row"><button type="button" className="btn btn-danger" onClick={() => (a.reset(), setEnding("all"))} data-testid="amendment-end-all">Withdraw everything now</button></span> : null}
        {ending ? null : <ActionStatus a={a} testId="amendment-ending" />}
        {d.history.length ? <History d={d} /> : null}
      </div>
      {ending ? (
        <ReasonDialog title={ending === "all" ? "Withdraw everything?" : `Withdraw part ${ending.part}?`} confirmLabel="Withdraw now" tone="danger" minLength={5} busy={a.busy} confirmDisabled={!fullName(name)} onConfirm={(r) => void withdraw(r)} onCancel={() => setEnding(null)} testId="amendment-end">
          <p>It counts at once. Work that waits then needs a person. To open it again, all three people decide again.</p>
          <NameField id={`${id}-n`} value={name} onChange={setName} testId="amendment-end-name" />
          {a.error ? <ActionStatus a={a} testId="amendment-ending" /> : null}
        </ReasonDialog>
      ) : null}
    </section>
  );
}

function Decision({ d }: { d: AmendmentState }) {
  const x = d.decision!;
  return (
    <div className="stack" data-testid="amendment-decision">
      <p style={{ margin: 0 }}>{x.person_name} decided on {formatUtc(x.created_at)} about the file with the digest <code title={x.document_sha256}>{short(x.document_sha256)}</code>.{x.withdrawn ? " This decision was withdrawn." : ""}</p>
      <ul style={{ margin: 0 }}>
        {x.reviews.map((r) => (
          <li key={r.role} data-testid={`amendment-${r.role}`}>
            {ROLE[r.role]} ({r.role === "L00" ? x.l00_actor : x.l06_actor}): {r.at ? `${r.person_name} ${r.result === "ACCEPTED" ? "accepted" : "did not accept"} on ${formatUtc(r.at)}. ${r.remarks}` : "the review is missing"}
          </li>
        ))}
      </ul>
    </div>
  );
}

function Part({ p, d, name, setName, onChange, onEnd }: { p: AmendmentPart; d: AmendmentState; name: string; setName: (v: string) => void; onChange: () => void; onEnd: () => void }) {
  const [open, setOpen] = useState(false);
  const possible = p.evidence.every((e) => e.reference || e.by_person);
  return (
    <div className="card card-pad stack" data-testid={`amendment-part-${p.part}`} data-in-force={p.in_force}>
      <div className="btn-row" style={{ justifyContent: "space-between" }}>
        <strong>{p.part}. {p.title}</strong>
        <span className={`badge badge-${p.in_force ? "ok" : "warn"}`}>{p.in_force ? "In force" : p.answer === false ? "Declined" : "Not in force"}</span>
      </div>
      {p.in_force && p.since ? <p style={{ margin: 0 }}>In force since {formatUtc(p.since)}.</p> : null}
      {p.part === 4 ? <p className="small" style={{ margin: 0 }} data-testid="amendment-money">Only for pieces that are not about money. Every piece about money still waits for a person until part 6 is in force as well.</p> : null}
      {p.missing.length ? <p style={{ margin: 0 }}>Missing: {p.missing.join("; ")}.</p> : null}
      <details open={p.answer && !p.in_force ? true : undefined}>
        <summary>Evidence{p.evidence_confirmed_by && p.evidence_confirmed_at ? `, confirmed by ${p.evidence_confirmed_by} on ${formatUtc(p.evidence_confirmed_at)}` : ""}</summary>
        <ul style={{ margin: 0 }}>
          {p.evidence.map((e) => <li key={e.item}>{e.title}: {e.reference ? <span className="muted" style={{ overflowWrap: "anywhere" }}>{e.reference}</span> : `open, ${e.why}`}</li>)}
        </ul>
      </details>
      {p.answer && !p.evidence_confirmed_by && d.may_confirm_evidence && possible && !open ? <span className="btn-row"><button type="button" className="btn btn-primary" onClick={() => setOpen(true)} data-testid={`evidence-${p.part}`}>Confirm the evidence</button></span> : null}
      {open ? <Evidence p={p} d={d} name={name} setName={setName} onDone={() => (setOpen(false), onChange())} onClose={() => setOpen(false)} /> : null}
      {p.in_force && d.may_withdraw ? <span className="btn-row"><button type="button" className="btn" onClick={onEnd} data-testid={`amendment-end-${p.part}`}>Withdraw this part</button></span> : null}
    </div>
  );
}

function NameField({ id, value, onChange, testId }: { id: string; value: string; onChange: (v: string) => void; testId: string }) {
  return <div className="field"><label htmlFor={id}>Your first and last name</label><input id={id} className="input" autoComplete="name" required maxLength={120} value={value} onChange={(e) => onChange(e.target.value)} data-testid={testId} /></div>;
}

function Sentence({ text, checked, onChange, testId }: { text: string; checked: boolean; onChange: (v: boolean) => void; testId: string }) {
  return <label className="check-row"><input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} data-testid={testId} /> <span>{text}</span></label>;
}

/** The person picks the file that was read; only the digest leaves the computer. */
function FileField({ label, sha, onChange, testId }: { label: string; sha: string | null; onChange: (v: string | null) => void; testId: string }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input id={id} className="input" type="file" data-testid={testId} aria-describedby={`${id}-h`} onChange={(e) => { const f = e.target.files?.[0]; onChange(null); if (f) void fileDigest(f).then(onChange, () => onChange(null)); }} />
      <span id={`${id}-h`} className="field-hint">{sha ? <>Digest: <code style={{ overflowWrap: "anywhere" }}>{sha}</code></> : "The file is not sent. Only its digest is recorded."}</span>
    </div>
  );
}

interface Once { sha: string | null; setSha: (v: string | null) => void; name: string; setName: (v: string) => void }

function Decide({ d, once: { sha, setSha, name, setName }, onDone }: { d: AmendmentState; once: Once; onDone: () => void }) {
  const id = useId();
  const a = useAction();
  const [open, setOpen] = useState(false);
  const [answers, setAnswers] = useState<Record<number, boolean>>({});
  const [f, setF] = useState({ l00: "", l06: "", accept: false });
  const set = (x: Partial<typeof f>) => setF((o) => ({ ...o, ...x }));
  const ready = !!sha && d.parts.every((p) => p.part in answers) && !!f.l00.trim() && !!f.l06.trim() && fullName(name) && f.accept;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!ready || !sha) return;
    if (await a.run(async () => {
      await amendmentApi.decide({ document_sha256: sha, answers: d.parts.map((p) => ({ part: p.part, accepted: answers[p.part] })), l00_actor: f.l00.trim(), l06_actor: f.l06.trim(), person_name: name.trim(), accept: true });
      onDone();
      return "Recorded in your name. Now the two named people review it.";
    })) setOpen(false);
  };
  if (!open)
    return (
      <>
        <span className="btn-row"><button type="button" className="btn btn-primary" onClick={() => setOpen(true)} data-testid="amendment-decide">{d.decision ? "Decide again" : "Decide as founder"}</button></span>
        <ActionStatus a={a} testId="amendment-deciding" />
      </>
    );
  return (
    <form className="stack" onSubmit={(e) => void submit(e)} aria-label="Decision of the founder" data-testid="amendment-form">
      {d.decision && !d.decision.withdrawn ? <Notice tone="warn">A new decision ends the one before it at once, with its reviews and evidence.</Notice> : null}
      <FileField label="The file that you read" sha={sha} onChange={setSha} testId="amendment-file" />
      {d.parts.map((p) => (
        <fieldset key={p.part} className="field" style={{ border: 0, padding: 0, margin: 0 }}>
          <legend>{p.part}. {p.title}</legend>
          <span className="btn-row">
            {([[true, "Yes"], [false, "No, as today"]] as const).map(([v, t]) => (
              <label key={t} className="check-row"><input type="radio" name={`${id}-${p.part}`} checked={answers[p.part] === v} onChange={() => setAnswers((o) => ({ ...o, [p.part]: v }))} data-testid={`answer-${p.part}-${v ? "yes" : "no"}`} /> <span>{t}</span></label>
            ))}
          </span>
        </fieldset>
      ))}
      <datalist id={`${id}-people`}>{d.people.map((x) => <option key={x} value={x} />)}</datalist>
      <div className="form-grid">
        <div className="field"><label htmlFor={`${id}-l00`}>Account of the integration lead (L00)</label><input id={`${id}-l00`} className="input" list={`${id}-people`} required maxLength={200} value={f.l00} onChange={(e) => set({ l00: e.target.value })} data-testid="amendment-l00" /></div>
        <div className="field"><label htmlFor={`${id}-l06`}>Account of the independent person (L06)</label><input id={`${id}-l06`} className="input" list={`${id}-people`} required maxLength={200} value={f.l06} onChange={(e) => set({ l06: e.target.value })} data-testid="amendment-l06" /></div>
        <NameField id={`${id}-n`} value={name} onChange={setName} testId="amendment-name" />
      </div>
      <Sentence text={d.statements.decision} checked={f.accept} onChange={(accept) => set({ accept })} testId="amendment-accept" />
      <span className="btn-row">
        <button type="submit" className="btn btn-primary" disabled={!ready || a.busy} data-testid="amendment-submit">{a.busy ? "Recording…" : "Decide in my name"}</button>
        <button type="button" className="btn" disabled={a.busy} onClick={() => setOpen(false)}>Close</button>
      </span>
      <ActionStatus a={a} testId="amendment-deciding" />
    </form>
  );
}

function Review({ role, d, once: { sha, setSha, name, setName }, onDone }: { role: "L00" | "L06"; d: AmendmentState; once: Once; onDone: () => void }) {
  const id = useId();
  const a = useAction();
  const [f, setF] = useState({ result: "" as "" | "ACCEPTED" | "NOT_ACCEPTED", remarks: "", accept: false });
  const set = (x: Partial<typeof f>) => setF((o) => ({ ...o, ...x }));
  const other = !!sha && !!d.decision && sha !== d.decision.document_sha256;
  const ready = !!sha && !other && !!f.result && f.remarks.trim().length >= 5 && fullName(name) && f.accept;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!ready || !sha || !d.decision || !f.result) return;
    await a.run(async () => {
      await amendmentApi.review({ role, decision_seq: d.decision!.seq, decision_sha256: d.decision!.decision_sha256, document_sha256: sha, result: f.result as "ACCEPTED" | "NOT_ACCEPTED", remarks: f.remarks.trim(), person_name: name.trim(), accept: true });
      onDone();
      return "Recorded in your name.";
    });
  };
  return (
    <form className="stack" onSubmit={(e) => void submit(e)} aria-label={`Review: ${ROLE[role]}`} data-testid={`review-${role}`}>
      <strong>Your review as {ROLE[role].toLowerCase()} ({role})</strong>
      <FileField label="The file that you read" sha={sha} onChange={setSha} testId={`review-${role}-file`} />
      {other ? <Notice tone="warn">This is another file than the one the founder decided about.</Notice> : null}
      <span className="btn-row" role="radiogroup" aria-label="Result">
        {([["ACCEPTED", "I accept it"], ["NOT_ACCEPTED", "I do not accept it"]] as const).map(([v, t]) => (
          <label key={v} className="check-row"><input type="radio" name={`${id}-r`} checked={f.result === v} onChange={() => set({ result: v })} data-testid={`review-${role}-${v}`} /> <span>{t}</span></label>
        ))}
      </span>
      <div className="field"><label htmlFor={`${id}-m`}>Your remarks</label><textarea id={`${id}-m`} className="textarea" required minLength={5} maxLength={2000} value={f.remarks} onChange={(e) => set({ remarks: e.target.value })} data-testid={`review-${role}-remarks`} /></div>
      <NameField id={`${id}-n`} value={name} onChange={setName} testId={`review-${role}-name`} />
      <Sentence text={d.statements[role === "L00" ? "l00" : "l06"]} checked={f.accept} onChange={(accept) => set({ accept })} testId={`review-${role}-accept`} />
      <span className="btn-row"><button type="submit" className="btn btn-primary" disabled={!ready || a.busy} data-testid={`review-${role}-submit`}>{a.busy ? "Recording…" : "Record my review"}</button></span>
      <ActionStatus a={a} testId={`review-${role}`} />
    </form>
  );
}

/** One confirmation for the whole part. The server filled the list; only what no record holds is named here. */
function Evidence({ p, d, name, setName, onDone, onClose }: { p: AmendmentPart; d: AmendmentState; name: string; setName: (v: string) => void; onDone: () => void; onClose: () => void }) {
  const id = useId();
  const a = useAction();
  const [added, setAdded] = useState<Record<string, string>>({});
  const [accept, setAccept] = useState(false);
  const outside = p.evidence.filter((e) => !e.reference);
  const ready = outside.every((e) => (added[e.item] ?? "").trim().length >= 3) && fullName(name) && accept;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!ready) return;
    await a.run(async () => {
      await amendmentApi.evidence({ part: p.part, seen: p.evidence_seen, added: outside.map((x) => ({ item: x.item, reference: added[x.item].trim() })), person_name: name.trim(), accept: true });
      onDone();
    });
  };
  return (
    <form className="stack" onSubmit={(e) => void submit(e)} aria-label={`Evidence of part ${p.part}`} data-testid="evidence-form">
      {outside.map((e) => (
        <div className="field" key={e.item}><label htmlFor={`${id}-${e.item}`}>{e.title}. Where can it be seen?</label><input id={`${id}-${e.item}`} className="input" required maxLength={500} value={added[e.item] ?? ""} onChange={(v) => setAdded((o) => ({ ...o, [e.item]: v.target.value }))} data-testid={`evidence-place-${e.item}`} /></div>
      ))}
      <NameField id={`${id}-n`} value={name} onChange={setName} testId="evidence-name" />
      <Sentence text={d.statements.evidence} checked={accept} onChange={setAccept} testId="evidence-accept" />
      <span className="btn-row">
        <button type="submit" className="btn btn-primary" disabled={!ready || a.busy} data-testid="evidence-submit">{a.busy ? "Recording…" : "Confirm in my name"}</button>
        <button type="button" className="btn" disabled={a.busy} onClick={onClose}>Close</button>
      </span>
      <ActionStatus a={a} testId="evidence" />
    </form>
  );
}

const SAID = { DECISION: "decided as founder", REVIEW: "reviewed", EVIDENCE: "confirmed the evidence", WITHDRAWN: "withdrew" } as const;

function History({ d }: { d: AmendmentState }) {
  const title = (n: number | null) => (n === null ? "everything" : `part ${n}`);
  return (
    <details data-testid="amendment-history">
      <summary>History ({d.history.length})</summary>
      <ul>
        {d.history.map((h) => (
          <li key={h.seq}>
            {formatUtc(h.created_at)}: {h.person_name} {SAID[h.kind]}
            {h.kind === "WITHDRAWN" ? ` ${title(h.part)}` : h.kind === "EVIDENCE" ? ` for ${title(h.part)}` : h.kind === "REVIEW" ? ` as ${ROLE[h.review_role!].toLowerCase()}: ${h.result === "ACCEPTED" ? "accepted" : "not accepted"}` : `: yes to ${Object.entries(h.parts ?? {}).filter(([, v]) => v).map(([k]) => k).join(", ") || "nothing"}`}
            {h.remarks ? `. ${h.remarks}` : "."} <span className="muted">File {short(h.document_sha256)}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}
