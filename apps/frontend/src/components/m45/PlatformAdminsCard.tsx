"use client";

/**
 * /admin for the Super Admin (Mission 45): who administers the platform, who is asked to join them, and what to do when one
 * of them is lost. An administrator confirms or refuses another person, ends another one's sessions and removes another one.
 * Never themselves, and never the last one: the backend decides, this page says so before.
 */
import Link from "next/link";
import { useCallback, useState } from "react";
import type { PlatformAdminList, PlatformAdminOut, PlatformAdminRequestOut } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { ADMIN_REASON_TEXT, adminApi } from "../../lib/admin-client";
import { formatUtc } from "../../lib/format";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ReasonDialog, useAction } from "../m37/common";
import { EmptyState, LoadingState, Notice, StatusBadge } from "../ui/primitives";

type Ask =
  | { what: "end"; who: PlatformAdminOut }
  | { what: "remove"; who: PlatformAdminOut }
  | { what: "confirm"; who: PlatformAdminRequestOut }
  | { what: "refuse"; who: PlatformAdminRequestOut };

const STATE: Record<string, string> = { open: "Waiting for an answer", confirmed: "Confirmed", refused: "Refused", expired: "Expired without an answer" };
const COMMAND = { background: "var(--surface-2, #f4f5f7)", padding: "8px 10px", borderRadius: 6, overflowX: "auto", margin: "4px 0 10px", whiteSpace: "pre-wrap", overflowWrap: "anywhere" } as const;

export function PlatformAdminsCard({ mode }: { mode: ApiMode }) {
  const list = useSandbox<PlatformAdminList>(mode, useCallback(() => adminApi.platformAdmins(), []));
  const [ask, setAsk] = useState<Ask | null>(null);
  const a = useAction();
  const d = list.state.data;
  const err = list.state.error;
  const done = (text: string) => {
    list.refresh();
    return text;
  };
  const act = (reason: string) => {
    const x = ask as Ask;
    void a
      .run(async () => {
        if (x.what === "end") return done(`${(await adminApi.endPlatformAdminSessions(x.who.membership_id, reason)).revoked_sessions} open sessions of ${x.who.actor_id} ended.`);
        if (x.what === "remove") {
          await adminApi.removePlatformAdmin(x.who.membership_id, reason);
          return done(`${x.who.actor_id} is no longer a platform administrator and is signed out everywhere.`);
        }
        await adminApi.decidePlatformAdmin(x.who.request_id, x.what, reason);
        return done(x.what === "confirm" ? `${x.who.person_name} is a platform administrator now and can sign in.` : `The request for ${x.who.person_name} is refused.`);
      })
      .then(() => setAsk(null));
  };
  return (
    <section className="card" data-testid="platform-admins" aria-labelledby="padmins-h">
      <div className="card-head">
        <div>
          <h2 id="padmins-h">Platform administrators</h2>
          <p>People who manage every client. Each needs a second factor to sign in. The last one can never be removed.</p>
        </div>
      </div>
      <div className="card-body stack">
        <ActionStatus a={a} testId="padmins" />
        {list.state.status === "loading" ? <LoadingState label="Loading the administrators…" rows={2} /> : null}
        {err ? (
          <Notice tone={err.status === 403 ? "warn" : "bad"}>
            <span data-testid="padmins-error" data-code={err.error_code}>
              {ADMIN_REASON_TEXT[err.error_code] ?? err.message}
            </span>
          </Notice>
        ) : null}
        {d ? (
          <>
            {d.able_to_act < 2 ? (
              <Notice tone="warn">
                <span data-testid="padmins-only-one">Only one person can administer the platform. If that person is lost, a new one needs two people and a waiting time of {d.wait_hours} hours. Add a second administrator now.</span>
              </Notice>
            ) : null}
            <div className="table-wrap">
              <table data-testid="padmins-table">
                <thead>
                  <tr>
                    {["Administrator", "Account", "Last sign-in", "Open sessions", "Actions"].map((x) => (
                      <th key={x} scope="col">{x}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {d.items.map((m) => (
                    <tr key={m.membership_id} data-testid="padmin-row" data-actor={m.actor_id}>
                      <th scope="row">
                        {m.actor_id} {m.you ? <span className="badge badge-neutral">you</span> : null}
                        <div className="small muted">since {formatUtc(m.added_at)}</div>
                      </th>
                      <td><StatusBadge value={m.account_status} /></td>
                      <td>{m.last_sign_in_at ? formatUtc(m.last_sign_in_at) : "never"}</td>
                      <td>{m.open_sessions}</td>
                      <td>
                        {m.you ? (
                          <span className="small muted">
                            Your own sessions: <Link href="/session">Session &amp; sign-in</Link>. Another administrator changes your access.
                          </span>
                        ) : (
                          <span className="btn-row">
                            <button type="button" className="btn btn-sm" data-testid="padmin-end" disabled={a.busy} onClick={() => (a.reset(), setAsk({ what: "end", who: m }))}>
                              End all sessions
                            </button>
                            <button type="button" className="btn btn-sm btn-danger" data-testid="padmin-remove" disabled={a.busy} onClick={() => (a.reset(), setAsk({ what: "remove", who: m }))}>
                              Remove
                            </button>
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <h3 style={{ margin: "8px 0 0" }}>Requests for a new administrator</h3>
            {d.requests.length === 0 ? (
              <EmptyState icon="users" title="No request" testId="padmins-no-request">A request is made on the server, as described below, and then waits here for your answer.</EmptyState>
            ) : (
              <ul className="list" data-testid="padmin-requests">
                {d.requests.map((r) => (
                  <li key={r.request_id} className="list-row" data-testid="padmin-request" data-state={r.state} style={{ flexWrap: "wrap" }}>
                    <div className="grow" style={{ minWidth: 220 }}>
                      <div className="list-title">
                        {r.person_name} <span className="muted">({r.actor_id})</span> · {STATE[r.state]}
                      </div>
                      <div className="list-sub" style={{ whiteSpace: "normal" }}>
                        Asked by {r.requested_by} on {formatUtc(r.requested_at)}: “{r.reason}”.{" "}
                        {r.state === "open"
                          ? `Open until ${formatUtc(r.expires_at)}; from ${formatUtc(r.server_confirmation_from)} a second person can also confirm it on the server.`
                          : r.closed_by
                            ? `Answered by ${r.closed_by}${r.closed_in === "server" ? " on the server" : ""} on ${formatUtc(r.closed_at)}${r.closed_note ? `: “${r.closed_note}”` : ""}.`
                            : ""}
                      </div>
                    </div>
                    {r.state === "open" ? (
                      r.for_you ? (
                        <span className="small muted" data-testid="padmin-request-own">This is about you: another administrator has to answer.</span>
                      ) : (
                        <span className="btn-row">
                          <button type="button" className="btn btn-sm btn-success" data-testid="padmin-confirm" disabled={a.busy} onClick={() => (a.reset(), setAsk({ what: "confirm", who: r }))}>
                            Confirm
                          </button>
                          <button type="button" className="btn btn-sm" data-testid="padmin-refuse" disabled={a.busy} onClick={() => (a.reset(), setAsk({ what: "refuse", who: r }))}>
                            Refuse
                          </button>
                        </span>
                      )
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
            <details data-testid="padmins-how">
              <summary>How to add an administrator, or replace a lost one</summary>
              <div className="stack small" style={{ marginTop: 8 }}>
                <p>This is the one thing about people that starts on the server, on purpose: nobody can make an administrator of the platform from a page alone. 1. Somebody with access to the server makes the account:</p>
                <pre style={COMMAND}>sudo -E idp_admin.sh add PERSON@EXAMPLE.COM bn-platform-admins</pre>
                <p>2. It prints the next command, complete but for the names and the reason. That command asks for the person; it gives nothing yet.</p>
                <p>3. An administrator confirms the request here. Check with the person first, by phone or face to face.</p>
                <p>
                  <strong>If no administrator can sign in any more:</strong> a second person, who did not ask and is not the new one, confirms it on the server. While an administrator exists who could answer here, that is possible only {d.wait_hours} hours after the request:
                </p>
                <pre style={COMMAND}>python scripts/deploy_identity.py confirm-admin --request … --confirmed-by &quot;Full Name&quot;</pre>
                <p>To sign an administrator out everywhere from the server, for example after a stolen computer:</p>
                <pre style={COMMAND}>python scripts/deploy_identity.py end-sessions --actor … --by &quot;Full Name&quot; --reason &quot;…&quot;</pre>
              </div>
            </details>
          </>
        ) : null}
      </div>
      {ask ? (
        <ReasonDialog
          title={
            ask.what === "end"
              ? `End all sessions of ${ask.who.actor_id}?`
              : ask.what === "remove"
                ? `Remove ${ask.who.actor_id}?`
                : ask.what === "confirm"
                  ? `Make ${ask.who.person_name} a platform administrator?`
                  : `Refuse ${ask.who.person_name}?`
          }
          confirmLabel={ask.what === "end" ? "End all sessions" : ask.what === "remove" ? "Remove administrator" : ask.what === "confirm" ? "Confirm administrator" : "Refuse request"}
          tone={ask.what === "remove" || ask.what === "end" ? "danger" : ask.what === "confirm" ? "success" : "primary"}
          minLength={5}
          busy={a.busy}
          testId="padmin-dialog"
          onCancel={() => setAsk(null)}
          onConfirm={act}
        >
          <p>
            {ask.what === "end"
              ? "They are signed out everywhere at once and can sign in again. If their account at the sign-in provider is in wrong hands, lock it there too."
              : ask.what === "remove"
                ? "They lose access to the whole platform at once. Adding them again needs a new request."
                : ask.what === "confirm"
                  ? "They can then see and manage every client. Confirm only if you have spoken with this person and expected the request."
                  : "Nobody gets access. The person who asked can make a new request."}
          </p>
        </ReasonDialog>
      ) : null}
    </section>
  );
}
