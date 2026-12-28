"use client";

/**
 * The sign-in side of the team pages (Mission 47, PROPOSED ADR-0086): what happened at the sign-in service, a password that works once,
 * the state of one person, "repeat" and "new sign-in", and what administrators did. Nothing here is shown where the server does not
 * manage accounts. The backend decides everything; a one-time password lives only in the memory of the component that shows it.
 */
import { useCallback, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import { peopleApi, didText, type PeopleActivityList, type SignInResult, type SignInService, type SignInState } from "../../lib/people-client";
import type { TeamMember } from "../../lib/multiclient-client";
import { formatUtc } from "../../lib/format";
import { rolesText } from "../../lib/role-names";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, Pager, useAction } from "../m37/common";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { EmptyState, Notice, StatusBadge } from "../ui/primitives";
import { SectionState } from "../ui/resource";

/** null: not known yet, not permitted, or the server does not manage accounts. */
export function useSignInService(mode: ApiMode, tenantId: string, on: boolean): SignInService | null {
  const s = useSandbox<SignInService | null>(mode, useCallback(() => (on ? peopleApi.service(tenantId) : Promise.resolve(null)), [on, tenantId]));
  return s.state.data?.managed ? s.state.data : null;
}

/** One place on a page for the last answer of the sign-in service: also for somebody who is no longer in the list. */
export function useSignInOutcome(tid: string) {
  const [last, setLast] = useState<{ actor: string; name: string; r: SignInResult } | null>(null);
  const a = useAction();
  const { run, reset } = a;
  const show = useCallback((actor: string, name: string, r: SignInResult | null | undefined) => {
    reset();
    setLast(r ? { actor, name, r } : null);
  }, [reset]);
  const view = last ? (
    <>
      <SignInOutcome
        key={last.r.one_time_password ?? last.r.text}
        r={last.r}
        name={last.name}
        busy={a.busy}
        onRepeat={() => void run(async () => setLast({ ...last, r: await peopleApi.act(tid, last.actor, { action: "repeat" }) }))}
        onHide={() => setLast(null)}
      />
      <ActionStatus a={a} testId="sign-in-again" />
    </>
  ) : null;
  return { show, view };
}

/** What the sign-in service did. A password is shown once and is gone with "hide it". */
export function SignInOutcome({ r, name, onRepeat, onHide, busy = false }: { r: SignInResult; name: string; onRepeat?: () => void; onHide: () => void; busy?: boolean }) {
  const [copied, setCopied] = useState<"no" | "yes" | "failed">("no");
  const copy = (v: string) => {
    const p = navigator.clipboard?.writeText(v);
    if (!p) return setCopied("failed");
    p.then(() => setCopied("yes"), () => setCopied("failed"));
  };
  return (
    <div className={`notice ${r.done && !r.one_time_password ? "ok" : "warn"}`} role="status" data-testid="sign-in-outcome" data-done={r.done ? "yes" : "no"}>
      <div className="stack" style={{ gap: "0.5rem", width: "100%" }}>
        <strong>{r.done ? `Sign-in of ${name}` : `Done here, but not yet at the sign-in service for ${name}`}</strong>
        <span className="small">{r.text}{r.done ? "" : " You can safely repeat it."}</span>
        {r.one_time_password ? (
          <>
            <code className="mono" data-testid="one-time-password" style={{ overflowWrap: "anywhere" }}>{r.one_time_password}</code>
            <span className="small">Shown only now. It cannot be shown again; a new one can be made.</span>
          </>
        ) : null}
        <div className="btn-row">
          {r.one_time_password ? <button type="button" className="btn btn-sm" onClick={() => copy(r.one_time_password as string)}>{copied === "yes" ? "Copied" : copied === "failed" ? "Copy failed: select the text" : "Copy password"}</button> : null}
          {!r.done && onRepeat ? <button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={onRepeat} data-testid="sign-in-repeat-now">Repeat</button> : null}
          <button type="button" className="btn btn-sm" onClick={onHide} data-testid="sign-in-outcome-hide">{r.one_time_password ? "I have given it to the person: hide it" : "Hide"}</button>
        </div>
      </div>
    </div>
  );
}

const TONE: Record<SignInState["account"], string> = { ready: "ok", waiting: "pending", invited: "pending", off: "suspended", none: "failed", unknown: "failed", administrator: "ok" };
const LABEL: Record<SignInState["account"], string> = {
  ready: "Can sign in", waiting: "No password yet", invited: "Invited", off: "Cannot sign in", none: "No account", unknown: "Not known", administrator: "Platform administrator",
};

/** In the row of one person: asks the sign-in service only when somebody wants to know. */
export function MemberSignIn({ tid, m, service, self, onOutcome }: { tid: string; m: TeamMember; service: SignInService; self: boolean; onOutcome: (r: SignInResult) => void }) {
  const a = useAction();
  const [state, setState] = useState<SignInState | null>(null);
  const [asking, setAsking] = useState<"repeat" | "renew" | null>(null);
  const name = m.display_name || m.actor_id;
  const look = () => void a.run(async () => setState(await peopleApi.signIn(tid, m.actor_id)));
  const act = (action: "repeat" | "renew", said: boolean) =>
    void a
      .run(async () => {
        const r = await peopleApi.act(tid, m.actor_id, { action, ...(action === "renew" ? { spoke_with_person: said } : { address_checked: said }) });
        onOutcome(r);
        setState(null);
      })
      .then((ok) => (ok ? setAsking(null) : undefined));
  // A repeat gives a first password only on a server without e-mail; then somebody has to stand for the address.
  const again = () => (!service.mail && (m.status === "invited" || state?.account === "none" || state?.account === "waiting") ? (a.reset(), setAsking("repeat")) : act("repeat", false));
  return (
    <div className="stack" style={{ gap: "0.35rem" }} data-testid="member-sign-in">
      {state ? (
        <div className="stack" style={{ gap: "0.35rem" }} data-testid="sign-in-state" data-account={state.account} data-fits={state.fits ? "yes" : "no"}>
          <span><StatusBadge value={state.fits ? TONE[state.account] : "failed"} label={LABEL[state.account]} />{state.second_step ? <span className="small muted"> with an authenticator app</span> : null}</span>
          <span className="small">{state.text}</span>
          {self ? null : (
            <span className="btn-row">
              {state.may_repair ? <button type="button" className="btn btn-sm" disabled={a.busy} onClick={again} data-testid="sign-in-repeat">{state.account === "waiting" || state.account === "invited" || state.account === "none" ? (service.mail ? "Send the link again" : "Give a new password") : "Repeat"}</button> : null}
              {state.may_renew ? <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => (a.reset(), setAsking("renew"))} data-testid="sign-in-renew">Lost phone or password</button> : null}
            </span>
          )}
        </div>
      ) : (
        <button type="button" className="btn btn-sm btn-ghost" style={{ alignSelf: "flex-start" }} disabled={a.busy} onClick={look} data-testid="sign-in-look" aria-label={a.busy ? undefined : `Check sign-in of ${name}`}>{a.busy ? "Asking…" : "Check sign-in"}</button>
      )}
      {asking ? null : <ActionStatus a={a} testId="sign-in-action" />}
      {asking ? <Sure what={asking} name={name} mail={service.mail} a={a} onYes={() => act(asking, true)} onNo={() => setAsking(null)} /> : null}
    </div>
  );
}

function Sure({ what, name, mail, a, onYes, onNo }: { what: "repeat" | "renew"; name: string; mail: boolean; a: ReturnType<typeof useAction>; onYes: () => void; onNo: () => void }) {
  const [said, setSaid] = useState(false);
  return (
    <ConfirmDialog
      title={what === "renew" ? `A new sign-in for ${name}?` : `A password for ${name}?`}
      confirmLabel={what === "renew" ? "Give a new sign-in" : "Make the password"}
      confirmTone="primary"
      confirmDisabled={!said}
      busy={a.busy}
      testId="sign-in-dialog"
      onCancel={onNo}
      onConfirm={onYes}
    >
      <p>
        {what === "renew"
          ? `The old password and the old authenticator app stop working at once, and the person is signed out everywhere. Then ${mail ? "they get an e-mail with a link" : "you get a password that works once and give it to them"}.`
          : "You get a password that works once and give it to the person yourself."}
      </p>
      <label className="check-row"><input type="checkbox" checked={said} onChange={(e) => setSaid(e.target.checked)} data-testid="sign-in-said" />{" "}
        <span>{what === "renew" ? "I spoke with this person myself, by phone or face to face. The request is really theirs." : "I checked the e-mail address with this person myself."}</span></label>
      <ActionStatus a={a} testId="sign-in-action" />
    </ConfirmDialog>
  );
}

const PAGE = 20;

export function PeopleActivityCard({ mode, tenantId, everywhere = false }: { mode: ApiMode; tenantId: string; everywhere?: boolean }) {
  const [offset, setOffset] = useState(0);
  const list = useSandbox(mode, useCallback(() => peopleApi.activity(tenantId, { limit: PAGE, offset }).then((data) => ({ available: true as const, data })), [tenantId, offset]));
  return (
    <section className="card" aria-labelledby="people-did-h" data-testid="people-activity">
      <div className="card-head">
        <div>
          <h2 id="people-did-h">What administrators did</h2>
          <p>{everywhere ? "Every change of a person, a role or a client, on the whole platform." : "Every change of a person or a role."} From the protected record; nobody can change it.</p>
        </div>
        <button type="button" className="btn btn-sm" onClick={list.refresh}>Refresh</button>
      </div>
      <div className="card-body stack">
        <SectionState state={list.state} retry={list.retry} what="The record" contract="GET /sandbox/v1/clients/{tenant_id}/people-activity" testId="people-activity-state">
          {(d: PeopleActivityList) =>
            d.items.length === 0 ? (
              <EmptyState title="Nothing was changed yet" testId="people-activity-empty" />
            ) : (
              <>
                <div className="table-wrap" tabIndex={0} role="region" aria-label="What administrators did">
                  <table>
                    <thead><tr><th scope="col">When</th><th scope="col">What</th><th scope="col">Who was changed</th>{everywhere ? <th scope="col">Client</th> : null}<th scope="col">Done by</th></tr></thead>
                    <tbody>
                      {d.items.map((x) => (
                        <tr key={x.seq} data-testid="people-activity-row" data-action={x.action}>
                          <td className="small">{formatUtc(x.at)}</td>
                          <td>{didText(x.action)}{x.roles?.length ? <div className="cell-sub">{rolesText(x.roles)}</div> : null}{x.reason ? <div className="cell-sub">“{x.reason}”</div> : null}</td>
                          <td>{x.person ?? "—"}</td>
                          {everywhere ? <td>{x.client ?? "The platform"}</td> : null}
                          <td>{x.by ?? "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <Pager offset={offset} limit={PAGE} total={d.total} onChange={setOffset} testId="people-activity-pager" />
              </>
            )
          }
        </SectionState>
      </div>
    </section>
  );
}

/** On a server where accounts are made for the person: one sentence, so that nobody looks for a second step. */
export function SignInNote({ service }: { service: SignInService }) {
  return (
    <Notice tone="info">
      {service.mail
        ? "The person also gets their sign-in from here: an e-mail with a link to choose a password. Nothing has to be done anywhere else."
        : service.may_invite
          ? "This server sends no e-mail. You get a password that works once and give it to the person together with the invitation link."
          : "This server sends no e-mail, so only the platform administrator can invite people. Ask them to invite somebody here."}
    </Notice>
  );
}
