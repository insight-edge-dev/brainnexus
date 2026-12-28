"use client";

/**
 * Mission 45 (PROPOSED ADR-0078, beyond RC4): two people open real AI content on a server. The Super Admin approves the most that may be
 * spent and an end date, a reviewer compares the prices with the pages of the providers and confirms, and either of them ends it at once.
 * The backend decides everything; nothing here orders anything. On a development computer this section does not exist.
 */
import { useId, useState, type FormEvent } from "react";
import type { ActivationRecord, GenerationActivationOut, InvitationCreated } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import { EMAIL, invitationsApi } from "../../lib/onboarding-client";
import { activationApi, dayOf, microOf, usdOf } from "../../lib/spending-client";
import { providerName } from "../../lib/studio-client";
import { TokenOnce } from "../m39/TeamOnboarding";
import { SignInNote, useSignInService } from "../m47/PeopleSignIn";
import { ActionStatus, ReasonDialog, useAction } from "../m37/common";
import { Notice } from "../ui/primitives";
import { MissingList } from "./parts";

const PROVIDERS = ["openai", "elevenlabs", "heygen"] as const;
const amountsOf = (r: Pick<ActivationRecord, "openai_microcredits" | "elevenlabs_microcredits" | "heygen_microcredits" | "total_microcredits">) =>
  `${PROVIDERS.map((p) => `${providerName(p)} ${usdOf(r[`${p}_microcredits`])}`).join(", ")}, all together ${usdOf(r.total_microcredits)}`;

export function ServerActivation({ d, onChange }: { d: GenerationActivationOut; onChange: () => void }) {
  const a = useAction();
  const [ending, setEnding] = useState(false);
  const end = async (reason: string) => {
    if (await a.run(async () => (await activationApi.end({ reason }), onChange(), "Ended. This server orders nothing more."))) setEnding(false);
  };
  return (
    <section className="card" aria-labelledby="activation-h" data-testid="activation" data-open={d.open}>
      <div className="card-head">
        <div>
          <h2 id="activation-h">Real AI content on this server</h2>
          <p>Two people open it: the Super Admin and a reviewer. After that every client still needs its own budget, and every piece its own confirmation or standing approval.</p>
        </div>
        <span className={`badge badge-${d.open ? "ok" : "warn"}`} data-testid="activation-state">{d.open ? "Open" : "Closed"}</span>
      </div>
      <div className="card-body stack">
        {d.in_force ? (
          <p style={{ margin: 0 }} data-testid="activation-in-force">
            Until {dayOf(d.in_force.expires_at)}, at most: {amountsOf(d.in_force)}. Approved by {d.in_force.approved_by}, confirmed by {d.in_force.confirmed_by}.
          </p>
        ) : null}
        {d.missing.length ? <MissingList items={d.missing} testId="activation-missing" /> : null}
        {d.ended ? <p className="small muted" style={{ margin: 0 }} data-testid="activation-ended">Ended by {d.ended.by} on {formatUtc(d.ended.at)}: {d.ended.reason}</p> : null}
        <p className="small muted" style={{ margin: 0 }} data-testid="activation-used">Ordered on this server so far: {amountsOf(d.used)}. The limits count from the first order on, not anew with each approval.</p>
        {d.in_force ? (
          <p className="small muted" style={{ margin: 0 }} data-testid="activation-accounts">
            {d.accounts_read_at ? `Provider accounts read on ${formatUtc(d.accounts_read_at)}. ` : "The provider accounts are not read yet. "}
            {d.accounts_fresh ? "" : "The server reads them by itself, at the start and once a day. Until then no voice and no presenter is ordered."}
          </p>
        ) : null}
        {d.waiting ? (
          <div className="notice" data-testid="activation-waiting">
            <div>
              <strong>Waiting for the reviewer.</strong> {d.waiting.approved_by} approved on {formatUtc(d.waiting.approved_at)}: {amountsOf(d.waiting)}, until {dayOf(d.waiting.expires_at)}.
            </div>
          </div>
        ) : null}
        {d.why_not ? <Notice tone="warn">{d.why_not}</Notice> : null}
        {d.prices.length ? <Prices d={d} /> : null}
        {d.may_approve ? <OwnerForm key={d.waiting?.seq ?? d.in_force?.seq ?? 0} d={d} onDone={onChange} /> : null}
        {d.may_confirm ? <ReviewForm d={d} onDone={onChange} /> : null}
        {d.you === "reviewer" && !d.may_confirm && !d.why_not ? <p style={{ margin: 0 }} data-testid="activation-nothing">There is nothing to confirm now. The Super Admin approves first.</p> : null}
        {d.may_end ? (
          <span className="btn-row">
            <button type="button" className="btn btn-danger" onClick={() => (a.reset(), setEnding(true))} data-testid="activation-end">End real AI content now</button>
          </span>
        ) : null}
        {ending ? null : <ActionStatus a={a} testId="activation-ending" />}
        {d.you === "owner" ? <InviteReviewer organization={d.organization} /> : null}
      </div>
      {ending ? (
        <ReasonDialog title="End real AI content on this server?" confirmLabel="End it now" tone="danger" minLength={5} busy={a.busy} onConfirm={(r) => void end(r)} onCancel={() => setEnding(false)} testId="activation-end-dialog">
          <p>Nothing more is ordered from now on, also for pieces that are being made. What was already ordered is still billed. To open it again, both people decide again.</p>
          {a.error ? <ActionStatus a={a} testId="activation-ending" /> : null}
        </ReasonDialog>
      ) : null}
    </section>
  );
}

function Prices({ d }: { d: GenerationActivationOut }) {
  return (
    <details data-testid="activation-prices" open={d.may_confirm || undefined}>
      <summary>The price list of this server ({d.prices.length} {d.prices.length === 1 ? "price" : "prices"})</summary>
      <div className="table-wrap" tabIndex={0} role="region" aria-label="Price list">
        <table>
          <thead><tr><th scope="col">Provider</th><th scope="col">Model</th><th scope="col">For each</th><th scope="col">What is sent (USD)</th><th scope="col">What comes back (USD)</th></tr></thead>
          <tbody>
            {d.prices.map((p) => (
              <tr key={`${p.provider_id}-${p.model}`}>
                <td><a href={p.page} target="_blank" rel="noopener noreferrer" aria-label={`${providerName(p.provider_id)}: official price page, opens in a new tab`}>{providerName(p.provider_id)}</a></td>
                <td>{p.model}</td><td>{p.unit}</td><td>{p.usd_in ?? "not known"}</td><td>{p.usd_out ?? "not known"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="small muted">Each provider name opens its official price page. What your account pays can differ: compare with the account as well.</p>
    </details>
  );
}

function Statement({ text, checked, onChange, testId }: { text: string; checked: boolean; onChange: (v: boolean) => void; testId: string }) {
  return (
    <label className="check-row"><input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} data-testid={testId} /> <span>{text}</span></label>
  );
}

function OwnerForm({ d, onDone }: { d: GenerationActivationOut; onDone: () => void }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ openai: "", elevenlabs: "", heygen: "", total: "", days: "90", name: "", accept: false });
  const a = useAction();
  const set = (x: Partial<typeof f>) => setF((o) => ({ ...o, ...x }));
  const each = PROVIDERS.map((p) => (f[p].trim() === "" || f[p].trim() === "0" ? 0 : microOf(f[p])));
  const total = microOf(f.total);
  const days = /^\d{1,2}$/.test(f.days) ? Number(f.days) : 0;
  const known = each.every((m) => m !== null) && total !== null;
  const most = Math.max(...each.map((m) => m ?? 0));
  const wrong = !known ? null : most > d.most.provider_microcredits || total > d.most.total_microcredits ? `At most ${usdOf(d.most.provider_microcredits)} for one provider and ${usdOf(d.most.total_microcredits)} for all together.` : most > total ? "One provider cannot have more than all together." : most < 1 ? "Give an amount for at least one provider." : null;
  const ready = known && !wrong && days >= 1 && days <= d.most.days && f.name.trim().includes(" ") && f.accept && !!d.config_sha256;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!ready || total === null || !d.config_sha256) return;
    const ok = await a.run(async () => {
      await activationApi.approve({ openai_microcredits: each[0] ?? 0, elevenlabs_microcredits: each[1] ?? 0, heygen_microcredits: each[2] ?? 0, total_microcredits: total, days, config_sha256: d.config_sha256!, full_name: f.name.trim(), accept: true });
      onDone();
      return "Recorded in your name. Now the reviewer has to confirm it.";
    });
    if (ok) setOpen(false);
  };
  if (!open)
    return (
      <>
        <span className="btn-row"><button type="button" className="btn btn-primary" onClick={() => setOpen(true)} data-testid="activation-open">{d.in_force ? "Change the limits or the end date" : "Approve real AI content"}</button></span>
        <ActionStatus a={a} testId="activation-approve" />
      </>
    );
  return (
    <form className="stack" onSubmit={(e) => void submit(e)} data-testid="activation-form" aria-label="Approve real AI content on this server">
      <div className="form-grid">
        {PROVIDERS.map((p) => (
          <div className="field" key={p}><label htmlFor={`${id}-${p}`}>{providerName(p)}, at most (USD)</label><input id={`${id}-${p}`} className="input" inputMode="decimal" value={f[p]} placeholder="0" onChange={(e) => set({ [p]: e.target.value })} data-testid={`activation-${p}`} /></div>
        ))}
        <div className="field"><label htmlFor={`${id}-t`}>All together, at most (USD)</label><input id={`${id}-t`} className="input" inputMode="decimal" required value={f.total} onChange={(e) => set({ total: e.target.value })} data-testid="activation-total" /></div>
        <div className="field"><label htmlFor={`${id}-d`}>Ends after (days, at most {d.most.days})</label><input id={`${id}-d`} className="input" type="number" min={1} max={d.most.days} required value={f.days} onChange={(e) => set({ days: e.target.value })} data-testid="activation-days" /></div>
        <div className="field"><label htmlFor={`${id}-n`}>Your first and last name</label><input id={`${id}-n`} className="input" autoComplete="name" required maxLength={120} value={f.name} onChange={(e) => set({ name: e.target.value })} data-testid="activation-name" /></div>
      </div>
      <Statement text={d.owner_statement} checked={f.accept} onChange={(accept) => set({ accept })} testId="activation-accept" />
      {wrong ? <Notice tone="warn">{wrong}</Notice> : null}
      {d.in_force ? <p className="small muted" style={{ margin: 0 }}>What is in force now stays in force until the reviewer has confirmed the new amounts.</p> : null}
      <span className="btn-row">
        <button type="submit" className="btn btn-primary" disabled={!ready || a.busy} data-testid="activation-approve">{a.busy ? "Recording…" : "Approve in my name"}</button>
        <button type="button" className="btn" disabled={a.busy} onClick={() => setOpen(false)}>Close</button>
      </span>
      <ActionStatus a={a} testId="activation-approve" />
    </form>
  );
}

function ReviewForm({ d, onDone }: { d: GenerationActivationOut; onDone: () => void }) {
  const id = useId();
  const [checks, setChecks] = useState<string[]>([]);
  const [name, setName] = useState("");
  const [accept, setAccept] = useState(false);
  const a = useAction();
  const ready = d.checks.every((c) => checks.includes(c.id)) && accept && name.trim().includes(" ");
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!ready || !d.waiting) return;
    await a.run(async () => {
      await activationApi.confirm({ approval_seq: d.waiting!.seq, checks, full_name: name.trim(), accept: true });
      onDone();
      return "Confirmed in your name.";
    });
  };
  return (
    <form className="stack" onSubmit={(e) => void submit(e)} data-testid="review-form" aria-label="Confirm this approval">
      <strong>Your check</strong>
      {d.checks.map((c) => (
        <Statement key={c.id} text={c.text} checked={checks.includes(c.id)} onChange={(v) => setChecks((o) => (v ? [...o, c.id] : o.filter((x) => x !== c.id)))} testId={`review-${c.id}`} />
      ))}
      <Statement text={d.review_statement} checked={accept} onChange={setAccept} testId="review-accept" />
      <div className="field"><label htmlFor={`${id}-n`}>Your first and last name</label><input id={`${id}-n`} className="input" autoComplete="name" required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} data-testid="review-name" /></div>
      <p className="small muted" style={{ margin: 0 }}>Is a point not true? Then confirm nothing and tell the Super Admin. Everything stays closed.</p>
      <span className="btn-row"><button type="submit" className="btn btn-primary" disabled={!ready || a.busy} data-testid="review-submit">{a.busy ? "Recording…" : "Confirm in my name"}</button></span>
      <ActionStatus a={a} testId="review" />
    </form>
  );
}

function InviteReviewer({ organization }: { organization: string }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [created, setCreated] = useState<InvitationCreated | null>(null);
  const a = useAction();
  const service = useSignInService("connected-sandbox", organization, open);
  const byHand = !!service && !service.mail;
  const [checked, setChecked] = useState(false);
  const ready = name.trim().includes(" ") && EMAIL.test(email.trim()) && (!byHand || checked);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!ready) return;
    const ok = await a.run(async () => {
      setCreated(await invitationsApi.create(organization, { actor_id: `reviewer-${email.trim().toLowerCase().split("@")[0].replace(/[^a-z0-9_.-]/g, "-")}`, display_name: name.trim(), roles: ["financial_reviewer"], brand_id: null, email: email.trim(), ...(byHand ? { address_checked: checked } : {}) }));
      return "Invited. Send the link only to this person.";
    });
    if (ok) setOpen(false);
  };
  return (
    <div className="stack" data-testid="reviewer-invite">
      {created ? <TokenOnce client={organization} inv={created} onDismiss={() => setCreated(null)} /> : null}
      {open ? (
        <form className="stack" onSubmit={(e) => void submit(e)} aria-label="Invite the reviewer" data-testid="reviewer-form">
          <p className="small muted" style={{ margin: 0 }}>Somebody other than you, who wrote neither this program nor its price list. This person sees this section only, nothing of a client.{service ? "" : " On this server the sign-in account for the same e-mail address is made elsewhere first."}</p>
          {service ? <SignInNote service={service} /> : null}
          <div className="form-grid">
            <div className="field"><label htmlFor={`${id}-n`}>First and last name</label><input id={`${id}-n`} className="input" required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} data-testid="reviewer-name" /></div>
            <div className="field"><label htmlFor={`${id}-e`}>E-mail address</label><input id={`${id}-e`} className="input" type="email" required maxLength={128} value={email} onChange={(e) => setEmail(e.target.value)} data-testid="reviewer-email" /></div>
          </div>
          {byHand ? <Statement text="I checked this e-mail address with the person myself. This server sends no e-mail, so nothing else proves it." checked={checked} onChange={setChecked} testId="reviewer-checked" /> : null}
          <span className="btn-row">
            <button type="submit" className="btn btn-primary" disabled={!ready || a.busy} data-testid="reviewer-submit">{a.busy ? "Inviting…" : "Make the invitation"}</button>
            <button type="button" className="btn" disabled={a.busy} onClick={() => setOpen(false)}>Close</button>
          </span>
        </form>
      ) : (
        <span className="btn-row"><button type="button" className="btn" onClick={() => setOpen(true)} data-testid="reviewer-open">Invite the reviewer</button></span>
      )}
      <ActionStatus a={a} testId="reviewer" />
    </div>
  );
}
