"use client";

/**
 * /sign-up: an application to become a client, for a person without a sign-in (Mission 45, T41). Closed until the operator
 * opens it. An application creates nothing; its state can be read with the secret that is kept in this browser.
 */
import { useCallback, useEffect, useState } from "react";
import type { SignupLook, SignupOffer, SignupState } from "../../../contracts/generated";
import { rupeesOfPaisa, signUpApi } from "../../../lib/commercial-client";
import { formatUtc, platformLabel } from "../../../lib/format";
import type { ApiMode } from "../../../lib/mode";
import { useSandbox } from "../../../lib/use-sandbox";
import { ActionError } from "../../m37/common";
import { LoadingState, Notice } from "../../ui/primitives";
import { Card, CommercialPage } from "./kit";

const KEPT = "bn.sign-up";
const PLATFORMS = ["whatsapp", "youtube", "instagram", "facebook", "linkedin", "x", "telegram", "website"] as const;

function kept(): SignupLook | null {
  try {
    const v = JSON.parse(window.localStorage.getItem(KEPT) ?? "null") as SignupLook | null;
    return v && typeof v.request_id === "string" && typeof v.secret === "string" ? v : null;
  } catch {
    return null;
  }
}

export function SignUpView({ mode }: { mode: ApiMode }) {
  const [mine, setMine] = useState<SignupLook | null | undefined>(undefined);
  useEffect(() => {
    queueMicrotask(() => setMine(kept()));
  }, []);
  function keep(v: SignupLook | null) {
    try {
      if (v) window.localStorage.setItem(KEPT, JSON.stringify(v));
      else window.localStorage.removeItem(KEPT);
    } catch {
      /* no storage: the state can then be read only until the page is closed */
    }
    setMine(v);
  }
  return (
    <CommercialPage<SignupOffer> mode={mode} eyebrow="Welcome" title="Become a client" subtitle="Tell us about your company. A person reads it and answers." load={signUpApi.offer} loadingLabel="One moment…">
      {(offer) =>
        !offer.open ? (
          <Notice>
            <span data-testid="signup-closed">Applications are closed at the moment.</span>
          </Notice>
        ) : mine === undefined ? null : mine ? (
          <Waiting mode={mode} look={mine} again={() => keep(null)} />
        ) : (
          <Form offer={offer} onSent={keep} />
        )
      }
    </CommercialPage>
  );
}

function Waiting({ mode, look, again }: { mode: ApiMode; look: SignupLook; again: () => void }) {
  const load = useCallback(() => signUpApi.state(look), [look]);
  const r = useSandbox<SignupState>(mode, load);
  const s = r.state.data;
  return (
    <Card title="Your application" testId="signup-state">
      <div className="card-body stack" data-state={s?.state ?? "loading"}>
        {r.state.status === "error" ? (
          <ActionError error={r.state.error} testId="signup-state-error" />
        ) : !s ? (
          <LoadingState label="Reading its state…" rows={1} />
        ) : s.state === "waiting" ? (
          <p>
            We received it on {formatUtc(s.created_at)}. <strong>It waits for a decision.</strong> Come back to this page in this browser to see the answer.
          </p>
        ) : s.state === "approved" ? (
          <p>
            <strong>Welcome!</strong> Your application was approved. You get a personal link by which you sign in for the first time.
          </p>
        ) : (
          <p>
            <strong>We cannot take you on at the moment.</strong> {s.reason} Your name and your address were erased.
          </p>
        )}
        {r.state.status === "error" || (s && s.state !== "waiting") ? (
          <div>
            <button type="button" className="btn btn-sm" onClick={again} data-testid="signup-again">
              Write a new application
            </button>
          </div>
        ) : null}
      </div>
    </Card>
  );
}

const list = (v: string) =>
  v
    .split(/[,\n]/)
    .map((x) => x.trim())
    .filter(Boolean);
const tooMany = (v: string) => list(v).length > 30 || list(v).some((x) => x.length > 60);
const EMPTY = { company: "", website: "", contact_name: "", contact_email: "", brand_name: "", about: "", use: "", avoid: "", proof: "", plan_id: "" };
type Name = keyof typeof EMPTY;

function Form({ offer, onSent }: { offer: SignupOffer; onSent: (v: SignupLook) => void }) {
  const [v, setV] = useState(EMPTY);
  const [on, setOn] = useState<string[]>([]);
  const [agreed, setAgreed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [tried, setTried] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const typed = v.website.trim();
  const site = typed ? (/^https?:\/\//.test(typed) ? typed : `https://${typed}`) : null;
  const wrong: Partial<Record<Name | "agreed", string>> = {};
  if (v.company.trim().length < 2) wrong.company = "Please name your company.";
  if (site && !/^https?:\/\/[^\s<>"]+\.[^\s<>"]+$/.test(site)) wrong.website = "This is no address of a website.";
  if (v.contact_name.trim().length < 2) wrong.contact_name = "Please write your name.";
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v.contact_email.trim())) wrong.contact_email = "Please write your e-mail address.";
  if (v.brand_name.trim().length < 2) wrong.brand_name = "Please name the brand.";
  if (v.about.trim().length < 10) wrong.about = "Please write a little more.";
  if (tooMany(v.use)) wrong.use = "At most 30 words, each up to 60 characters.";
  if (tooMany(v.avoid)) wrong.avoid = "At most 30 words, each up to 60 characters.";
  if (v.proof.trim().length < 10) wrong.proof = "Please write a little more.";
  if (!agreed) wrong.agreed = "We need this to work on your application.";
  const field = (name: Name, label: string, max: number, x: { hint?: string; area?: boolean; type?: string } = {}) => {
    const w = tried ? wrong[name] : undefined;
    const p = { id: `su-${name}`, "data-testid": `su-${name}`, value: v[name], maxLength: max, disabled: busy, "aria-invalid": w ? true : undefined, "aria-describedby": w || x.hint ? `su-${name}-h` : undefined };
    return (
      <div className={`field${x.area ? " span-2" : ""}`}>
        <label htmlFor={`su-${name}`}>{label}</label>
        {x.area ? (
          <textarea {...p} className="textarea" onChange={(e) => setV({ ...v, [name]: e.target.value })} />
        ) : (
          <input {...p} className="input" type={x.type ?? "text"} onChange={(e) => setV({ ...v, [name]: e.target.value })} />
        )}
        {w || x.hint ? (
          <span id={`su-${name}-h`} className="field-hint" style={w ? { color: "var(--danger)" } : undefined}>
            {w ?? x.hint}
          </span>
        ) : null}
      </div>
    );
  };
  async function send() {
    setTried(true);
    if (Object.keys(wrong).length || busy) return;
    setBusy(true);
    setError(null);
    try {
      const r = await signUpApi.apply({
        company: v.company.trim(),
        website: site,
        contact_name: v.contact_name.trim(),
        contact_email: v.contact_email.trim(),
        brand_name: v.brand_name.trim(),
        about: v.about.trim(),
        language: null,
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || null,
        platforms: on,
        words_to_use: list(v.use),
        words_to_avoid: list(v.avoid),
        proof: v.proof.trim(),
        plan_id: v.plan_id || null,
        agreed: true,
      });
      onSent({ request_id: r.request_id, secret: r.secret });
    } catch (e) {
      setError(e);
      setBusy(false);
    }
  }
  return (
    <Card title="Your application" testId="signup-form">
      <form
        noValidate
        className="card-body stack"
        onSubmit={(e) => {
          e.preventDefault();
          void send();
        }}
      >
        <div className="form-grid">
          {field("company", "Company", 200)}
          {field("website", "Website (optional)", 290)}
          {field("contact_name", "Your name", 120)}
          {field("contact_email", "Your e-mail address at work", 254, { type: "email" })}
          {field("brand_name", "Brand that we make content for", 200)}
          <div className="field">
            <label htmlFor="su-plan">Plan (optional)</label>
            <select id="su-plan" className="select" value={v.plan_id} disabled={busy} data-testid="su-plan" onChange={(e) => setV({ ...v, plan_id: e.target.value })}>
              <option value="">I do not know yet</option>
              {offer.plans.map((p) => (
                <option key={p.plan_id} value={p.plan_id}>
                  {p.name}
                  {p.price_month_paisa !== null ? `, ${rupeesOfPaisa(p.price_month_paisa)} a month` : ""}
                  {p.trial_days ? `, ${p.trial_days} days of trial` : ""}
                </option>
              ))}
            </select>
          </div>
          {field("about", "What does the company do, and whom do you want to reach?", 2000, { area: true })}
          <div className="field span-2" role="group" aria-labelledby="su-where">
            <span className="field-label" id="su-where">
              Where do you publish?
            </span>
            <div className="row">
              {PLATFORMS.map((p) => (
                <label key={p} className="check-row">
                  <input type="checkbox" checked={on.includes(p)} disabled={busy} onChange={(e) => setOn(e.target.checked ? [...on, p] : on.filter((x) => x !== p))} /> {platformLabel(p)}
                </label>
              ))}
            </div>
          </div>
          {field("use", "Words that belong to your brand (optional)", 1900, { area: true, hint: "With commas between them" })}
          {field("avoid", "Words that must never appear (optional)", 1900, { area: true, hint: "With commas between them" })}
          {field("proof", "How can you show that the accounts are yours?", 2000, { area: true, hint: "For example: we answer from the address on our website. Never send a password." })}
          <label className="check-row span-2">
            <input type="checkbox" checked={agreed} disabled={busy} data-testid="su-agreed" onChange={(e) => setAgreed(e.target.checked)} /> You may keep these answers while you decide. If you refuse, my name and my address are erased.
          </label>
          {tried && wrong.agreed ? (
            <span className="field-hint span-2" style={{ color: "var(--danger)" }}>
              {wrong.agreed}
            </span>
          ) : null}
        </div>
        {error ? <ActionError error={error} testId="signup-error" /> : null}
        <div>
          <button type="submit" className="btn btn-primary" disabled={busy} data-testid="su-send">
            {busy ? "Sending…" : "Send the application"}
          </button>
        </div>
      </form>
    </Card>
  );
}
