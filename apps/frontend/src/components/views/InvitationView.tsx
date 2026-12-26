"use client";

/**
 * /invitation#client=<client>&token=<token>: how an invited person gets in for the first time.
 *
 * The person signs in with the identity provider; /auth/callback then hands the invitation to the backend, which binds
 * it to exactly that identity (address or subject, roles, expiry, single use) or refuses. This page decides nothing.
 */
import { useEffect, useRef, useState } from "react";
import { authApi, safeIdpUrl } from "../../lib/auth-client";
import type { ApiMode } from "../../lib/mode";
import { keepInvitation, readInvitation, type Invitation } from "../../lib/sign-in-link";
import { errText } from "../forms/shared";
import { Notice, PageHeader } from "../ui/primitives";

export function InvitationView({ mode }: { mode: ApiMode }) {
  const [inv, setInv] = useState<Invitation | null | undefined>(undefined);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ran = useRef(false);
  useEffect(() => {
    if (ran.current) return;
    ran.current = true;
    const i = readInvitation(window.location.hash);
    window.history.replaceState(null, "", window.location.pathname); // the token leaves the address bar at once
    queueMicrotask(() => setInv(i));
  }, []);
  async function accept(i: Invitation) {
    setBusy(true);
    setError(null);
    try {
      const r = await authApi.invitationStart({ tenant_id: i.client, redirect_uri: `${window.location.origin}/auth/callback` });
      const url = safeIdpUrl(r.authorization_url);
      if (!url) throw new Error("The address of the sign-in service is not a safe one and was not opened.");
      keepInvitation(i);
      window.location.assign(url);
    } catch (e) {
      setError(errText(e));
      setBusy(false);
    }
  }
  return (
    <>
      <PageHeader eyebrow="Welcome" title="Your invitation" subtitle={inv ? `To work in ${inv.client}.` : undefined} />
      <div className="stack" data-testid="invitation" data-state={mode !== "connected-sandbox" ? "OFFLINE" : inv === undefined ? "reading" : inv ? "ready" : "incomplete"}>
        {mode !== "connected-sandbox" ? (
          <Notice tone="warn">Offline Demo Mode has no sign-in.</Notice>
        ) : inv === undefined ? (
          <p className="muted" role="status">
            One moment…
          </p>
        ) : inv ? (
          <>
            <p>Sign in with the account this invitation was made for. You then see your workspace. The invitation works once.</p>
            {error ? <Notice tone="bad">The invitation could not be used: {error}</Notice> : null}
            <p>
              <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void accept(inv)} data-testid="invitation-accept">
                {busy ? "One moment…" : "Accept and sign in"}
              </button>
            </p>
          </>
        ) : (
          <Notice tone="bad">This invitation link is incomplete. Open the whole link again, or ask the person who invited you for a new one.</Notice>
        )}
      </div>
    </>
  );
}
