"use client";

/**
 * Workspace → Team additions (Mission 39 lane G, lane H routes; PROPOSED beyond RC4; sandbox, pre-T00).
 * - InvitationsPanel  GET/POST /clients/{tenant_id}/invitations · POST …/invitations/{id}/revoke {expected_version, reason}
 * - MemberLifecycle   POST /clients/{tenant_id}/team/{actor_id}/lifecycle {to, expected_version, reason} (suspend,
 *                     reactivate, remove; LAST_ADMIN, SELF_ESCALATION, VERSION_CONFLICT surfaced) · GET …/events
 * The invitation token is shown exactly once, right after creation, for the administrator to hand over through a
 * trusted channel; it is held only in this component's memory and discarded on dismiss (never stored or logged).
 */
import { useCallback, useId, useState } from "react";
import { invitationLink } from "../../lib/sign-in-link";
import type { BrandOut, InvitationIn } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { EMAIL, INVITATION_STATUSES, INVITE_ROLES, MEMBER_TRANSITIONS, TTL_MAX_H, TTL_MIN_H, invitationsApi, memberLifecycleApi, type InvitationCreated, type InvitationOut } from "../../lib/onboarding-client";
import { BY_PLATFORM, mayGive, moneyRoleError, releaseRoleError, type TeamMember } from "../../lib/multiclient-client";
import { formatUtc, humanize } from "../../lib/format";
import { NOT_REPORTED, reported } from "../../lib/reported";
import { roleBlock, ROLE_REQUIREMENTS } from "../../lib/roles";
import { roleText, rolesText } from "../../lib/role-names";
import { useSandbox } from "../../lib/use-sandbox";
import { EmptyState, Notice, StatusBadge } from "../ui/primitives";
import { SectionState } from "../ui/resource";
import { ActionStatus, ReasonDialog, RoleNote, useAction, type WorkspaceScope } from "../m37/common";
import { SignInNote, SignInOutcome, useSignInOutcome } from "../m47/PeopleSignIn";
import { peopleApi, type SignInResult, type SignInService } from "../../lib/people-client";

/** What the team needs to know of the page: a client's workspace has it, and the page People & access for the platform's own people. */
export type TeamScope = Pick<WorkspaceScope, "tenantId" | "roles" | "actorId"> & { client: { state: { data: { brands: BrandOut[] } | null } } };

const SAFE_ACTOR = /^[A-Za-z0-9_.:@-]{3,128}$/;
const ACCOUNT_ID = /^[A-Za-z0-9_.:-]{2,64}$/;

function avail<T>(p: Promise<T>) {
  return p.then((data) => ({ available: true as const, data }));
}

/** "a, b" → ["a","b"]; blank → null (unrestricted). */
export function parseAccountIds(v: string): { ids: string[] | null; error: string | null } {
  const parts = v
    .split(/[\s,]+/)
    .map((x) => x.trim())
    .filter(Boolean);
  if (!parts.length) return { ids: null, error: null };
  const bad = parts.find((x) => !ACCOUNT_ID.test(x));
  if (bad) return { ids: null, error: `Accounts: "${bad}" is not the ID of an account` };
  if (parts.length > 50) return { ids: null, error: "Accounts: at most 50" };
  return { ids: [...new Set(parts)], error: null };
}

export function invitationErrors(v: { actor: string; name: string; roles: string[]; brand: string; email: string; subject: string; ttl: string; accounts: string }): string[] {
  const e: string[] = [];
  if (!SAFE_ACTOR.test(v.actor.trim())) e.push("User ID: 3 to 128 letters, digits or . _ : @ -");
  if (!v.name.trim()) e.push("Name: write how the person is called");
  if (v.roles.length === 0) e.push("Roles: choose at least one");
  if (v.roles.includes("tenant_admin") && v.brand) e.push("An administrator is there for the whole client: choose All brands");
  const money = moneyRoleError(v.roles, v.brand);
  if (money) e.push(money);
  const release = releaseRoleError(v.roles);
  if (release) e.push(release);
  if (v.email.trim() && !EMAIL.test(v.email.trim())) e.push("Email: this is not an email address");
  if (!v.email.trim() && !v.subject.trim()) e.push("Identity: write the email address the person signs in with");
  if (v.ttl.trim()) {
    const n = Number(v.ttl);
    if (!Number.isInteger(n) || n < TTL_MIN_H || n > TTL_MAX_H) e.push(`Expiry: a whole number of hours from ${TTL_MIN_H} to ${TTL_MAX_H}`);
  }
  const acc = parseAccountIds(v.accounts);
  if (acc.error) e.push(acc.error);
  return e;
}

export function InvitationsPanel({ mode, scope, service = null, offer, onSignIn }: { mode: ApiMode; scope: TeamScope; service?: SignInService | null; offer?: readonly string[]; onSignIn?: () => void }) {
  const tid = scope.tenantId as string;
  const [status, setStatus] = useState("");
  const load = useCallback(() => avail(invitationsApi.list(tid, status || null)), [tid, status]);
  const list = useSandbox(mode, load);
  const block = roleBlock(scope.roles, ROLE_REQUIREMENTS.teamAdmin);
  const act = useAction();
  const [created, setCreated] = useState<InvitationCreated | null>(null);
  const [revoking, setRevoking] = useState<InvitationOut | null>(null);
  const [formKey, setFormKey] = useState(0);
  const outcome = useSignInOutcome(tid);
  const sid = useId();
  return (
    <section className="card" aria-labelledby="inv-h" data-testid="ws-invitations">
      <div className="card-head">
        <div>
          <h2 id="inv-h">Invitations</h2>
          <p>A link works once and only for the invited person. Nobody has access before signing in with it.</p>
        </div>
        <div className="field" style={{ minWidth: 160 }}>
          <label htmlFor={sid}>Status</label>
          <select id={sid} className="select" data-testid="inv-filter" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All</option>
            {INVITATION_STATUSES.map((s) => (
              <option key={s} value={s}>
                {humanize(s)}
              </option>
            ))}
          </select>
        </div>
      </div>
      <div className="card-body stack">
        {created ? <TokenOnce key={created.invitation_id} client={tid} inv={created} onDismiss={() => setCreated(null)} /> : null}
        {outcome.view}
        <SectionState state={list.state} retry={list.retry} what="Invitations" contract="GET /sandbox/v1/clients/{tenant_id}/invitations" testId="inv-state">
          {(d) =>
            d.items.length === 0 ? (
              <EmptyState title={status ? "No invitation with this status" : "No invitation yet"} testId="inv-empty" />
            ) : (
              <div className="table-wrap">
                <table data-testid="inv-table">
                  <thead>
                    <tr>
                      <th scope="col">Invitee</th>
                      <th scope="col">Roles · scope</th>
                      <th scope="col">Status</th>
                      <th scope="col">Expires</th>
                      <th scope="col">
                        <span className="sr-only">Actions</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.items.map((i) => (
                      <tr key={i.invitation_id} data-testid="inv-row" data-invitation={i.invitation_id} data-status={i.status}>
                        <td>
                          <div className="cell-title">{i.display_name}</div>
                          <div className="cell-sub">
                            <code>{i.actor_id}</code> · {i.email_normalized ?? (i.subject_binding ? "bound to an ID of the sign-in service" : "not bound to a person")}
                          </div>
                        </td>
                        <td className="small">
                          {rolesText(i.roles)}
                          <div className="cell-sub">
                            {i.brand_id ?? "All brands"}
                            {i.account_ids?.length ? ` · accounts ${i.account_ids.join(", ")}` : ""}
                          </div>
                        </td>
                        <td>
                          <StatusBadge value={i.status === "pending" ? "pending" : i.status === "accepted" ? "ok" : "failed"} label={humanize(i.status)} />
                          {i.failed_attempts > 0 ? <div className="cell-sub">{i.failed_attempts} failed identity check(s)</div> : null}
                        </td>
                        <td className="small">{formatUtc(i.expires_at)}</td>
                        <td>
                          <button type="button" className="btn btn-sm btn-danger" data-testid="inv-revoke" disabled={!!block || act.busy || i.status !== "pending"} onClick={() => setRevoking(i)}>
                            Revoke
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
          }
        </SectionState>
        <InvitationForm
          key={formKey}
          brands={scope.client.state.data?.brands ?? []}
          busy={act.busy}
          service={service}
          offer={offer}
          mine={scope.roles}
          disabledReason={block ?? (service && !service.may_invite ? "Only the platform administrator can invite people on this server." : null)}
          onSubmit={(body) =>
            void act
              .run(async () => {
                const r = await invitationsApi.create(tid, body);
                setCreated(r);
                setFormKey((k) => k + 1);
                return `Invitation for ${r.actor_id} created; it expires ${formatUtc(r.expires_at)}.`;
              })
              .then(() => {
                list.refresh();
                onSignIn?.();
              })
          }
        />
        <RoleNote reason={block} testId="inv-role-note" />
        <ActionStatus a={act} testId="inv-action" />
      </div>
      {revoking ? (
        <ReasonDialog
          title={`Revoke the invitation for ${revoking.display_name}?`}
          confirmLabel="Revoke invitation"
          tone="danger"
          busy={act.busy}
          testId="inv-revoke-dialog"
          onCancel={() => setRevoking(null)}
          onConfirm={(reason) =>
            void act
              .run(async () => {
                const r = await invitationsApi.revoke(tid, revoking.invitation_id, revoking.version, reason);
                outcome.show(revoking.actor_id, revoking.display_name, r.sign_in);
                return `Invitation ${r.status}.`;
              })
              .then(() => {
                setRevoking(null);
                list.refresh();
                onSignIn?.();
              })
          }
        >
          <p>A revoked invitation is final; the roster entry it created is removed. Version {revoking.version} is sent so a concurrent change is refused.</p>
        </ReasonDialog>
      ) : null}
    </section>
  );
}

export function TokenOnce({ client, inv, onDismiss }: { client: string; inv: InvitationCreated; onDismiss: () => void }) {
  const [copied, setCopied] = useState<"no" | "yes" | "link" | "failed">("no");
  const [signIn, setSignIn] = useState<SignInResult | null>(inv.sign_in ?? null);
  const again = useAction();
  const token = inv.token;
  if (token == null) {
    // Idempotent replay of an earlier create: the backend never re-reveals a token (it keeps only its hash).
    return (
      <div className="notice warn" role="status" data-testid="inv-token-replayed">
        <span>
          This invitation for {inv.display_name} was already created by an earlier identical request. Its token was shown only
          on that first response and cannot be shown again; revoke it and invite again if the token was lost.
        </span>
        <button type="button" className="btn btn-sm" onClick={onDismiss}>Dismiss</button>
      </div>
    );
  }
  const link = invitationLink(window.location.origin, { client, token });
  const copy = (text: string, what: "yes" | "link") => {
    const done = navigator.clipboard?.writeText(text);
    if (!done) return setCopied("failed");
    done.then(
      () => setCopied(what),
      () => setCopied("failed"),
    );
  };
  return (
    <div className="notice warn" role="region" aria-label="Invitation token, shown once" data-testid="inv-token-once">
      <div className="stack" style={{ gap: "0.5rem", width: "100%" }}>
        <strong>Shown once: hand this invitation link to {inv.display_name} through a trusted channel.</strong>
        <span className="small">The system keeps only its hash; it cannot be shown again. It works only for the identity it is bound to, and expires {formatUtc(inv.expires_at)}.</span>
        <code className="mono" data-testid="inv-link" style={{ overflowWrap: "anywhere" }}>
          {link}
        </code>
        <span className="small">The token in it, on its own:</span>
        <code className="mono" data-testid="inv-token" style={{ overflowWrap: "anywhere" }}>
          {token}
        </code>
        <div className="btn-row">
          <button type="button" className="btn btn-sm" data-testid="inv-link-copy" onClick={() => copy(link, "link")}>
            {copied === "link" ? "Link copied" : "Copy link"}
          </button>
          <button type="button" className="btn btn-sm" data-testid="inv-token-copy" onClick={() => copy(token, "yes")}>
            {copied === "yes" ? "Copied" : copied === "failed" ? "Copy failed: select the text" : "Copy token"}
          </button>
          <button type="button" className="btn btn-sm btn-primary" data-testid="inv-token-dismiss" onClick={onDismiss}>
            I have handed it over: hide it
          </button>
        </div>
        {signIn ? (
          <SignInOutcome
            key={signIn.one_time_password ?? signIn.text}
            r={signIn}
            name={inv.display_name}
            busy={again.busy}
            // the address was confirmed in the form a moment ago; the same step is only tried again
            onRepeat={() => void again.run(async () => setSignIn(await peopleApi.act(client, inv.actor_id, { action: "repeat", address_checked: true })))}
            onHide={() => setSignIn(null)}
          />
        ) : null}
        <ActionStatus a={again} testId="inv-sign-in" />
      </div>
    </div>
  );
}

/** The person starts without any brand; an administrator then chooses them under Access. */
const CHOOSE = "*choose";

function InvitationForm({ brands, busy, disabledReason, service, offer, mine, onSubmit }: { brands: BrandOut[]; busy: boolean; disabledReason: string | null; service: SignInService | null; offer?: readonly string[]; mine: readonly string[] | null | undefined; onSubmit: (b: InvitationIn) => void }) {
  const id = useId();
  const [actor, setActor] = useState("");
  const [name, setName] = useState("");
  const [roles, setRoles] = useState<string[]>([]);
  const [brand, setBrand] = useState("");
  const [email, setEmail] = useState("");
  const [subject, setSubject] = useState("");
  const [ttl, setTtl] = useState("");
  const [accounts, setAccounts] = useState("");
  const [checked, setChecked] = useState(false);
  const offered = (offer ?? INVITE_ROLES).filter((r) => (!service || service.roles.includes(r)) && mayGive(r, mine));
  const byHand = !!service && !service.mail; // no e-mail service: whoever invites stands for the address
  const errs = invitationErrors({ actor, name, roles, brand, email, subject, ttl, accounts });
  if (service && !email.trim() && subject.trim()) errs.push("Email: the sign-in is made for this address");
  if (byHand && service.may_invite && !checked) errs.push("Email: check the address with the person and tick the box");
  return (
    <form
      className="card card-pad stack"
      data-testid="inv-form"
      aria-labelledby={`${id}-h`}
      onSubmit={(e) => {
        e.preventDefault();
        if (errs.length || disabledReason) return;
        const acc = parseAccountIds(accounts).ids;
        onSubmit({
          actor_id: actor.trim(),
          display_name: name.trim(),
          roles,
          brand_id: brand === CHOOSE ? null : brand || null,
          ...(brand === CHOOSE ? { choose_access: true } : {}),
          ...(acc ? { account_ids: acc } : {}),
          ...(email.trim() ? { email: email.trim() } : {}),
          ...(subject.trim() ? { subject: subject.trim() } : {}),
          ...(ttl.trim() ? { expires_in_hours: Number(ttl) } : {}),
          ...(byHand ? { address_checked: checked } : {}),
        });
      }}
    >
      <h3 id={`${id}-h`}>Invite a person</h3>
      {service ? <SignInNote service={service} /> : null}
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-a`}>User ID</label>
          <input id={`${id}-a`} className="input" data-testid="inv-actor" value={actor} maxLength={128} onChange={(e) => setActor(e.target.value)} aria-describedby={`${id}-a-h`} />
          <span id={`${id}-a-h`} className="field-hint">You choose it, for example asha.verma. Records keep it, so it stays the same.</span>
        </div>
        <div className="field">
          <label htmlFor={`${id}-n`}>Name</label>
          <input id={`${id}-n`} className="input" data-testid="inv-name" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-e`}>Email the person signs in with</label>
          <input id={`${id}-e`} className="input" type="email" autoComplete="off" data-testid="inv-email" value={email} maxLength={254} onChange={(e) => setEmail(e.target.value)} aria-describedby={`${id}-e-h`} />
          <span id={`${id}-e-h`} className="field-hint">{service ? "The sign-in is made for this address. Somebody who has one already keeps it." : "It must be exactly the confirmed address of the account they sign in with, not a second address."}</span>
        </div>
        {service ? null : <div className="field">
          <label htmlFor={`${id}-s`}>ID in the sign-in service (optional)</label>
          <input id={`${id}-s`} className="input" autoComplete="off" data-testid="inv-subject" value={subject} maxLength={255} onChange={(e) => setSubject(e.target.value)} aria-describedby={`${id}-s-h`} />
          <span id={`${id}-s-h`} className="field-hint">Only when you know it; the email address is enough.</span>
        </div>}
        {offer ? null : <><div className="field">
          <label htmlFor={`${id}-b`}>Brands the person sees</label>
          <select id={`${id}-b`} className="select" data-testid="inv-brand" value={brand} onChange={(e) => setBrand(e.target.value)}>
            <option value="">Every brand of the organization</option>
            <option value={CHOOSE}>None yet: I choose the brands afterwards</option>
            {brands.map((b) => (
              <option key={b.brand_id} value={b.brand_id}>
                {b.name} ({b.brand_id})
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-x`}>Only these accounts (optional)</label>
          <input id={`${id}-x`} className="input" data-testid="inv-accounts" value={accounts} placeholder="all accounts" onChange={(e) => setAccounts(e.target.value)} aria-describedby={`${id}-x-h`} />
          <span id={`${id}-x-h`} className="field-hint">IDs of accounts, separated by commas. Empty means every account of the brands above.</span>
        </div></>}
        <div className="field">
          <label htmlFor={`${id}-t`}>The link works for (hours)</label>
          <input id={`${id}-t`} className="input" inputMode="numeric" data-testid="inv-ttl" value={ttl} placeholder="72" onChange={(e) => setTtl(e.target.value)} />
        </div>
      </div>
      <fieldset className="field" style={{ border: 0, padding: 0, margin: 0 }}>
        <legend className="field-label">Roles</legend>
        <div className="chip-row">
          {offered.map((r) => (
            <label key={r} className="check-row">
              <input type="checkbox" data-testid={`inv-role-${r}`} checked={roles.includes(r)} onChange={(e) => setRoles(e.target.checked ? [...roles, r] : roles.filter((x) => x !== r))} /> {roleText(r)}
            </label>
          ))}
        </div>
        <span className="field-hint">{service ? "The sign-in service gets the same roles in the same step. " : "A role counts only when the sign-in service gives it to the person too. "}Administrators, approvers, billing approvers, financial reviewers and the two release roles need a second factor to sign in. The financial reviewer signs content under financial rules.{offered.some((r) => r === "billing_approver") ? " A billing approver settles orders whose cost is unclear and allows spending, for this organization only." : ""}{offered.some((r) => r !== "billing_approver" && BY_PLATFORM.includes(r)) ? " A release reviewer checks one publication on their own, and a release approver gives the GO for it: two different people, and neither of them made it." : ""}</span>
      </fieldset>
      {byHand && service.may_invite ? (
        <label className="check-row"><input type="checkbox" data-testid="inv-checked" checked={checked} onChange={(e) => setChecked(e.target.checked)} /> <span>I checked this e-mail address with the person myself. This server sends no e-mail, so nothing else proves it.</span></label>
      ) : null}
      {errs.length ? (
        <ul className="muted small" data-testid="inv-errors">
          {errs.map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
      ) : null}
      <div>
        <button type="submit" className="btn btn-primary" data-testid="inv-create" disabled={busy || errs.length > 0 || !!disabledReason}>
          Create invitation
        </button>
      </div>
    </form>
  );
}

// ---- member lifecycle -----------------------------------------------------------------------------------------
const VERB: Record<string, string> = { active: "Reactivate", suspended: "Suspend", removed: "Remove" };

export function MemberLifecycle({ tid, m, block, busyOuter, onChanged }: { tid: string; m: TeamMember; block: string | null; busyOuter: boolean; onChanged: (signIn?: SignInResult | null) => void }) {
  const act = useAction();
  const [to, setTo] = useState<"active" | "suspended" | "removed" | null>(null);
  const [history, setHistory] = useState(false);
  const allowed = MEMBER_TRANSITIONS[m.status ?? ""] ?? [];
  const versionKnown = typeof m.version === "number";
  return (
    <div className="stack" style={{ gap: "0.35rem" }}>
      <div className="btn-row">
        {allowed.map((t) => (
          <button
            key={t}
            type="button"
            className={`btn btn-sm ${t === "active" ? "btn-success" : t === "removed" ? "btn-danger" : ""}`}
            data-testid={`team-lc-${t}`}
            disabled={!!block || act.busy || busyOuter || !versionKnown}
            onClick={() => setTo(t)}
          >
            {VERB[t]}
          </button>
        ))}
        <button type="button" className="btn btn-sm btn-ghost" data-testid="team-history" aria-expanded={history} onClick={() => setHistory((v) => !v)}>
          {history ? "Hide history" : "History"}
        </button>
      </div>
      <ActionStatus a={act} testId="team-lc" />
      {history ? <MemberEvents tid={tid} actorId={m.actor_id} /> : null}
      {to ? (
        <ReasonDialog
          title={`${VERB[to]} ${m.display_name || m.actor_id}?`}
          confirmLabel={VERB[to]}
          tone={to === "active" ? "success" : "danger"}
          busy={act.busy}
          testId="team-lc-dialog"
          onCancel={() => setTo(null)}
          onConfirm={(reason) => {
            let signIn: SignInResult | null | undefined;
            void act
              .run(async () => {
                const r = await memberLifecycleApi.transition(tid, m.actor_id, to, m.version as number, reason);
                signIn = r.sign_in;
                return `${m.actor_id} is now ${reported(r.status ?? null)}.`;
              })
              .then((ok) => {
                // The dialog closes either way so a refusal (e.g. LAST_ADMIN) is visible in the row; reload only on success.
                setTo(null);
                if (ok) onChanged(signIn);
              });
          }}
        >
          <p>
            {to === "removed"
              ? "Removal is final: every session of this person is revoked, their client memberships and pending invitations end, and the roster entry cannot come back."
              : to === "suspended"
                ? "Every session of this person is revoked at once; they cannot act for this client until reactivated. The last active administrator cannot be suspended."
                : "The person regains the roles listed for them at their next sign-in."}
          </p>
        </ReasonDialog>
      ) : null}
    </div>
  );
}

function MemberEvents({ tid, actorId }: { tid: string; actorId: string }) {
  const load = useCallback(() => avail(memberLifecycleApi.events(tid, actorId)), [tid, actorId]);
  const ev = useSandbox("connected-sandbox", load);
  return (
    <SectionState state={ev.state} retry={ev.retry} what="Member history" contract="GET /sandbox/v1/clients/{tenant_id}/team/{actor_id}/events" testId="team-events-state">
      {(d) =>
        d.items.length === 0 ? (
          <p className="small muted" data-testid="team-events-empty">
            Nothing has changed for this person yet.
          </p>
        ) : (
          <ol className="list small" data-testid="team-events">
            {d.items.map((e, i) => (
              <li key={e.event_id ?? i} className="list-row" data-testid="team-event">
                <span>
                  {reported(e.from_status)} → <strong>{reported(e.to_status)}</strong> · {e.reason ?? NOT_REPORTED}
                </span>
                <span className="muted">
                  {e.created_at ? formatUtc(e.created_at) : NOT_REPORTED} · {reported(e.changed_by)}
                </span>
              </li>
            ))}
          </ol>
        )
      }
    </SectionState>
  );
}

export function AccountScopeNote() {
  return (
    <Notice tone="info">
      Brands and accounts chosen for a person only take access away: with accounts chosen, the person sees and uses those accounts and automations and no other. Every request is
      checked again.
    </Notice>
  );
}
