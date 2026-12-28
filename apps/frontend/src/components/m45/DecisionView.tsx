"use client";

/**
 * One request for a decision (Mission 45): what exactly is decided, the evidence with its state, the options side by side with
 * what each one does, a recommendation, what nobody knows, the risk, who has it and until when. Looking decides nothing. A
 * decision is sent with the version and the fingerprint this page shows; when either changed, the server refuses it.
 */
import Link from "next/link";
import { useCallback, useEffect, useId, useState } from "react";
import type { DecisionCard, PassportView } from "../../contracts/generated";
import { contentApi, contentHref } from "../../lib/content-client";
import { shortId } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { intentKey } from "../../lib/multiclient-client";
import { openChecks, passportApi } from "../../lib/passport-client";
import { RECORD_NOTE, reasonText, recordText } from "../../lib/plain-text";
import { sandboxApi } from "../../lib/sandbox-client";
import { useSandbox } from "../../lib/use-sandbox";
import { decisionHref, localText, placeQuery, workApi } from "../../lib/work-client";
import { ActionError, ActionStatus, ConnectedOnly, useAction } from "../m37/common";
import { Kv, SectionGate } from "../m41/common";
import { useTrail } from "../shell/Trail";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Icon } from "../ui/Icon";
import { Notice, PageHeader } from "../ui/primitives";
import { AssignPerson } from "./AssignPerson";
import { ApprovalChecks } from "./PassportPanel";
import { PieceControl } from "./PieceControl";

const POINT = { ok: ["badge-ok", "In order"], warn: ["badge-warn", "Look at it"], bad: ["badge-bad", "Wrong"], unknown: ["badge-warn", "Not known"] } as const;
const STATE = { open: ["badge-info", "Waits for a decision"], approved: ["badge-ok", "Approved"], rejected: ["badge-bad", "Rejected"], withdrawn: ["badge-neutral", "Withdrawn"], expired: ["badge-bad", "Time is over"], superseded: ["badge-neutral", "Replaced by a newer version"] } as const;
const RISK = { low: ["badge-ok", "Low"], medium: ["badge-warn", "Medium"], high: ["badge-bad", "High"] } as const;
type Option = DecisionCard["options"][number];
/** What an approval for publication is about: exactly the passport the person saw and the open points they confirmed. */
type About = { passport_sha256?: string | null; confirmed_checks?: string[] };

export function DecisionView({ mode, approvalId, tenant }: { mode: ApiMode; approvalId: string; tenant: string | null }) {
  const load = useCallback(() => workApi.decision(approvalId, tenant), [approvalId, tenant]);
  const card = useSandbox<DecisionCard>(mode, load);
  const back = (
    <Link className="btn" href="/approvals">
      <Icon name="arrow" size={15} /> All decisions
    </Link>
  );
  if (mode !== "connected-sandbox")
    return (
      <>
        <PageHeader eyebrow="Decisions" title="One decision" actions={back} />
        <ConnectedOnly what="The page of a decision" />
      </>
    );
  return (
    <SectionGate state={card.state} retry={card.retry} what="This request" testId="decision-state" rows={3}>
      {(d) => <Card d={d} mode={mode} tenant={tenant} back={back} onChange={card.refresh} />}
    </SectionGate>
  );
}

function Card({ d, mode, tenant, back, onChange }: { d: DecisionCard; mode: ApiMode; tenant: string | null; back: React.ReactNode; onChange: () => void }) {
  const a = useAction();
  const [ask, setAsk] = useState<Option | null>(null);
  const b = d.bound_to;
  const step = d.group === "working_step"; // the record of our own work, not words somebody publishes
  useTrail([tenant && b.client && { level: "client", label: b.client, href: `/platform${placeQuery({ client: tenant })}` }, b.brand && { level: "brand", label: b.brand }, b.property && { level: "property", label: b.property }]);
  return (
    <div className="stack" data-testid="decision" data-state={d.state} data-version={b.version}>
      <PageHeader eyebrow="Decisions" title={step ? reasonText(d.title) : d.title} subtitle={[b.client, b.brand, b.property].filter(Boolean).join(" · ")} actions={back} />
      <section className="card card-pad stack" aria-label="State and recommendation">
        <span className="row" style={{ gap: "0.5rem", flexWrap: "wrap" }}>
          <span className={`badge ${STATE[d.state][0]}`} data-testid="decision-badge">{STATE[d.state][1]}</span>
          <span>{d.state_reason}</span>
        </span>
        {ask ? null : <ActionStatus a={a} testId="decision" />}
        <div data-testid="decision-advice" data-option={d.recommendation.option ?? ""}>
          <Notice tone={d.recommendation.option === "approve" ? "ok" : d.recommendation.option === null ? "info" : "warn"}>
            <strong>{d.recommendation.headline}.</strong>
            {d.recommendation.because.length ? (
              <ul style={{ margin: "0.3rem 0 0", paddingLeft: "1.1rem" }}>
                {d.recommendation.because.map((x) => (
                  <li key={x}>{x}</li>
                ))}
              </ul>
            ) : null}
          </Notice>
        </div>
        <p className="small muted" style={{ margin: 0 }}>The recommendation follows fixed rules from the evidence below. No AI decides. {d.nothing_happened}</p>
        {d.now ? <p style={{ margin: 0 }} data-testid="decision-now"><strong>The piece now: {d.now.label}.</strong> {d.now.detail ? d.now.detail[0].toUpperCase() + d.now.detail.slice(1) : null}</p> : null}
        {d.content_id ? (
          <span className="btn-row">
            <Link className="btn btn-primary" href={contentHref(d.content_id, tenant, b.piece_version)} data-testid="decision-open-content">
              Look at the content first
            </Link>
            {tenant ? <Link className="btn" href={`/platform${placeQuery({ client: tenant, piece: d.content_id })}`} data-testid="decision-open-map">Where this piece stands</Link> : null}
          </span>
        ) : null}
      </section>
      <div className="grid grid-main">
        <div className="stack">
          <section className="card" aria-labelledby="evidence-h">
            <div className="card-head">
              <h2 id="evidence-h">Evidence</h2>
            </div>
            <ul className="list" data-testid="decision-evidence">
              {d.evidence.map((p) => (
                <li key={p.key} className="list-row" data-testid="decision-point" data-key={p.key} data-state={p.state} style={{ flexWrap: "wrap" }}>
                  <span className={`badge ${POINT[p.state][0]}`}>{POINT[p.state][1]}</span>
                  <span className="grow" style={{ minWidth: 200 }}>
                    <span className="list-title">{p.label}</span>
                    <span className="list-sub" style={{ whiteSpace: "normal", display: "block" }}>{p.detail}</span>
                  </span>
                  {p.link && !d.content_id ? <Link className="btn btn-sm" href={p.link} data-testid="decision-point-open">Open it</Link> : null}
                </li>
              ))}
            </ul>
          </section>
          {d.text ? (
            <section className="card" aria-labelledby="text-h">
              <div className="card-head"><h2 id="text-h">{step ? "What is decided" : "The text"}</h2></div>
              <div className="card-body"><div className="draft" tabIndex={0} role="group" aria-labelledby="text-h" data-testid="decision-text">{step ? recordText(d.text) : d.text}</div>{step ? <p className="small muted mt-1">{RECORD_NOTE}</p> : null}</div>
            </section>
          ) : null}
          {d.options.length ? (
            <section aria-labelledby="options-h" className="stack">
              <h2 id="options-h" style={{ margin: 0 }}>Your options</h2>
              <div style={{ display: "grid", gap: "0.75rem", gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))" }} data-testid="decision-options">
                {d.options.map((o) => (
                  <article key={o.key} className="card card-pad stack" data-testid={`decision-option-${o.key}`} data-allowed={o.allowed} data-advised={d.recommendation.option === o.key} style={{ gap: "0.5rem" }}>
                    <h3 style={{ margin: 0 }}>{o.label}</h3>
                    <p className="small" style={{ margin: 0 }}><strong>What happens:</strong> {o.effect}</p>
                    <p className="small muted" style={{ margin: 0 }}><strong>Can it be undone?</strong> {o.undo}</p>
                    {o.key === "wait" ? null : (
                      <>
                        <button type="button" className={`btn btn-sm${o.key === "reject" ? " btn-danger" : o.key.startsWith("approve") ? " btn-success" : ""}`} disabled={!o.allowed || a.busy || !b.asset_hash} onClick={() => (a.reset(), setAsk(o))} data-testid={`decide-${o.key}`}>
                          {o.label}…
                        </button>
                        {o.allowed ? null : <span className="reason">{o.reason}</span>}
                      </>
                    )}
                  </article>
                ))}
              </div>
            </section>
          ) : null}
          <section className="card" aria-labelledby="earlier-h">
            <div className="card-head"><h2 id="earlier-h">Earlier decisions</h2></div>
            {d.earlier.length === 0 ? (
              <p className="card-body small muted" style={{ margin: 0 }} data-testid="decision-earlier-none">Nobody has decided anything for this brand yet.</p>
            ) : (
              <ul className="list" data-testid="decision-earlier">
                {d.earlier.map((x) => (
                  <li key={`${x.approval_id}-${x.at}`} className="list-row" data-testid="decision-past" data-counts={x.counts} style={{ flexWrap: "wrap" }}>
                    <span className={`badge ${x.counts ? (x.approved ? "badge-ok" : "badge-bad") : "badge-neutral"}`}>{x.approved ? "Approved" : "Rejected"}{x.counts ? "" : ", no longer valid"}</span>
                    <span className="grow" style={{ minWidth: 180 }}>
                      <span className="list-title" style={{ whiteSpace: "normal" }}>{x.approval_id === d.approval_id ? "This request" : <Link href={decisionHref(x.approval_id, tenant)}>{x.same_piece ? "An earlier version of this piece" : x.title}</Link>}</span>
                      <span className="list-sub" style={{ whiteSpace: "normal", display: "block" }}>{x.by}, {localText(x.at)}{x.note ? `: ${x.note}` : ""}</span>
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
        <div className="stack">
          <section className="card" aria-labelledby="who-h">
            <div className="card-head"><h2 id="who-h">Who decides, until when</h2></div>
            <div className="card-body stack">
              <AssignPerson kind="approval" refId={d.approval_id} tenant={tenant} mayGive={d.state === "open"} onChange={onChange} />
              <dl className="kv">
                <Kv label="People who may decide" value={d.owner.people.map((x) => x.name).join(", ") || (d.signatures.missing.some((m) => m.includes("financial reviewer")) ? "Nobody: no other person of the team has the role Financial reviewer" : "Nobody: an approver who did not work on it is missing")} />
                <Kv label="Signatures" value={`${d.signatures.have} of ${d.signatures.needed}${d.signatures.missing.length ? ` · missing: ${d.signatures.missing.join(", ")}` : ""}`} />
                <Kv label="Request ends" value={d.deadline.expires_at ? localText(d.deadline.expires_at) : "No end is set"} />
                <Kv label="Planned day" value={d.deadline.planned_for ?? "No day is set"} />
              </dl>
            </div>
          </section>
          {d.content_id && d.state === "open" ? <PieceControl mode={mode} contentId={d.content_id} tenant={tenant} stamp={d.approval_id} onChange={onChange} /> : null}
          <section className="card" aria-labelledby="effect-h">
            <div className="card-head"><h2 id="effect-h">Effect and risk</h2></div>
            <div className="card-body stack">
              <p style={{ margin: 0 }} data-testid="decision-effect">{d.effect}</p>
              <p style={{ margin: 0 }} data-testid="decision-risk" data-level={d.risk.level}>
                <span className={`badge ${RISK[d.risk.level][0]}`}>Risk: {RISK[d.risk.level][1]}</span> {d.risk.because.join(" ")}
              </p>
              {d.uncertainty.length ? (
                <div data-testid="decision-uncertainty">
                  <strong className="small">What nobody knows</strong>
                  <ul className="small" style={{ margin: "0.3rem 0 0", paddingLeft: "1.1rem" }}>
                    {d.uncertainty.map((u) => (
                      <li key={u}>{u}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </div>
          </section>
          <section className="card" aria-labelledby="bound-h">
            <div className="card-head"><h2 id="bound-h">What exactly is decided</h2></div>
            <dl className="kv card-body" data-testid="decision-bound">
              {b.piece_version === null ? null : <Kv label="Version of the piece" value={b.piece_version} />}
              {b.files === null ? null : <Kv label="Files" value={b.files} />}
              <Kv label="Version of the request" value={b.version} />
              <Kv label="Fingerprint" value={b.asset_hash ? shortId(b.asset_hash, 16) : null} mono />
              <Kv label="Asked by" value={d.requested_by} />
              <Kv label="Asked on" value={localText(d.requested_at)} />
              {d.decided_by ? <Kv label="Decided by" value={d.decided_by} /> : null}
              {d.note ? <Kv label="Note" value={d.note} /> : null}
              {b.changed_since ? <Kv label="An earlier decision ended" value={localText(b.changed_since)} /> : null}
            </dl>
          </section>
        </div>
      </div>
      {ask ? <Confirm d={d} o={ask} tenant={tenant} busy={a.busy} error={a.error} onCancel={() => setAsk(null)} onSend={(note, key, about) => void a.run(async () => { const msg = await send(d, ask.key, tenant, note, key, about); setAsk(null); onChange(); return msg; })} /> : null}
    </div>
  );
}

const SIGNED = "Your signature is recorded. The approval is not complete yet: another person has to sign as well. This page names who is missing.";

async function send(d: DecisionCard, o: Option["key"], tenant: string | null, note: string, key: string, about: About): Promise<string> {
  const asset_hash = d.bound_to.asset_hash ?? "";
  const content_version = d.bound_to.version;
  if (d.content_id && d.bound_to.piece_version) {
    const body = { asset_hash, content_version, expected_version: d.bound_to.piece_version };
    if (o === "request_revision") {
      await contentApi.requestRevision(d.content_id, tenant, { ...body, feedback: note }, key);
      return "The new version is asked for. This one is refused with your words.";
    }
    if (o === "reject") {
      await contentApi.reject(d.content_id, tenant, { ...body, note }, key);
      return "Rejected. Nothing of it goes out.";
    }
    const r = await contentApi.approve(d.content_id, tenant, { ...body, note: note || null, for_publication: o === "approve_for_publication", ...about }, key);
    return r.approval_decision === "GO" ? "Approved: exactly this version. Nothing was posted by it." : SIGNED;
  }
  const r = await sandboxApi.decideApproval(d.approval_id, { decision: o === "reject" ? "reject" : "approve", asset_hash, content_version, note: note || null }, key);
  return r.decision === "GO" ? "Approved: exactly this version." : r.decision === "PENDING" ? SIGNED : "Rejected.";
}

function Confirm({ d, o, tenant, busy, error, onSend, onCancel }: { d: DecisionCard; o: Option; tenant: string | null; busy: boolean; error: unknown; onSend: (note: string, key: string, about: About) => void; onCancel: () => void }) {
  const id = useId();
  const [note, setNote] = useState("");
  const [key] = useState(() => intentKey("decision")); // one intent: a second click of the same dialog never decides twice
  const must = o.key === "reject" || o.key === "request_revision";
  const against = o.key.startsWith("approve") && d.recommendation.option !== "approve";
  const publish = o.key === "approve_for_publication" && d.content_id ? d.content_id : null;
  const [passport, setPassport] = useState<PassportView | null>(null);
  const [failed, setFailed] = useState<unknown>(null);
  const [confirmed, setConfirmed] = useState<string[]>([]);
  useEffect(() => {
    if (!publish) return;
    let on = true;
    passportApi.passport(publish, tenant).then((p) => on && setPassport(p), (e: unknown) => on && setFailed(e));
    return () => { on = false; };
  }, [publish, tenant]);
  const open = passport ? openChecks(passport.checks) : null;
  const checked = !publish || (!!open && !open.stops.length && open.look.every((c) => confirmed.includes(c.key)));
  const ok = checked && ((!must && !against) || note.trim().length >= 5);
  const about: About = publish && passport ? { passport_sha256: passport.passport_sha256, confirmed_checks: confirmed } : {};
  return (
    <ConfirmDialog title={`${o.label}?`} confirmLabel={o.label} confirmTone={o.key === "reject" ? "danger" : o.key === "request_revision" ? "primary" : "success"} busy={busy} confirmDisabled={!ok} testId="decision-dialog" onCancel={onCancel} onConfirm={() => ok && onSend(note.trim(), key, about)}>
      <p><strong>{d.title}</strong></p>
      <p>{o.effect}</p>
      {publish && passport ? <ApprovalChecks checks={passport.checks} confirmed={confirmed} onChange={setConfirmed} /> : null}
      {publish && !passport && !failed ? <p className="small muted" role="status">Reading the checks of this piece…</p> : null}
      {failed ? <ActionError error={failed} testId="decision-checks-failed" /> : null}
      {against ? <Notice tone="warn">The recommendation is not to approve this now. Write why you do it anyway.</Notice> : null}
      <div className="field">
        <label htmlFor={id}>{must ? "Why (recorded; the team reads it)" : against ? "Why anyway (recorded)" : "Note (optional, recorded)"}</label>
        <textarea id={id} className="textarea" maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} data-testid="decision-note" />
      </div>
      {error ? <ActionError error={error} testId="decision-refused" /> : null}
    </ConfirmDialog>
  );
}
