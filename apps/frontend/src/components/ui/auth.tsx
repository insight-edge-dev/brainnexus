"use client";

import Link from "next/link";
import { useShellStatus } from "../shell/ShellStatus";
import { Notice } from "./primitives";

/**
 * Approver-action notice from the browser session (GET /auth/v1/session). Display only: the backend decides whether a
 * decision needs MFA and refuses it when the session does not satisfy that; this notice never enables or hides a
 * control and never claims an MFA state the backend did not report.
 */
export function ApproverMfaNotice() {
  const { mode, auth } = useShellStatus();
  if (mode === "offline-demo") return null;
  const r = auth.status === "ok" ? auth.data : null;
  if (!r) return null;
  if (r.state !== "SIGNED_IN") {
    return (
      <Notice tone="warn" icon="lock">
        <span data-testid="approver-mfa-notice" data-state={r.state}>
          No signed-in browser session: decisions here are made by the sandbox dev principal and stay synthetic. A named
          human approver must <Link href="/session">sign in</Link> with multi-factor authentication for approver actions.
        </span>
      </Notice>
    );
  }
  if (r.session.mfa === "VERIFIED") {
    return (
      <Notice tone="ok" icon="lock">
        <span data-testid="approver-mfa-notice" data-state="VERIFIED">
          Signed in with multi-factor authentication verified for this session.
        </span>
      </Notice>
    );
  }
  return (
    <Notice tone="warn" icon="lock">
      <span data-testid="approver-mfa-notice" data-state={r.session.mfa}>
        MFA required for approver actions: this session reports multi-factor authentication as{" "}
        <strong>{r.session.mfa === "NOT_VERIFIED" ? "not verified" : "not reported"}</strong>
        {r.session.mfa_required_roles.length ? ` (roles requiring MFA: ${r.session.mfa_required_roles.join(", ")})` : ""}. The backend refuses decisions that need it.
      </span>
    </Notice>
  );
}
