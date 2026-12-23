"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { authApi, safeIdpUrl } from "../../lib/auth-client";
import { sessionDisplayName } from "../../lib/session-reader";
import { PORTAL_LABEL, findPortalNav, portalKind } from "../../lib/portal";
import { ModeIndicator } from "../ModeIndicator";
import { summarizeHealth, useShellStatus } from "./ShellStatus";

function initials(id: string): string {
  const parts = id.split(/[-_\s]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "") + (parts[1]?.[0] ?? "")).toUpperCase() || "OP";
}

export function Topbar() {
  const pathname = usePathname() ?? "/";
  const { mode, health, context, auth, refreshAuth, portal } = useShellStatus();
  const kind = portalKind(portal.status === "ok" ? portal.data : null);
  const found = findPortalNav(kind, pathname);
  const title = found?.entry.label ?? "Not found";
  const h = summarizeHealth(mode, health);
  const [signingOut, setSigningOut] = useState(false);
  const [signOutError, setSignOutError] = useState<string | null>(null);
  const session = auth.status === "ok" && auth.data?.state === "SIGNED_IN" ? auth.data.session : null;

  /** Real POST /auth/v1/logout (revokes the server session); then re-reads the session. */
  async function signOut() {
    setSigningOut(true);
    setSignOutError(null);
    try {
      const r = await authApi.logout();
      refreshAuth();
      const url = safeIdpUrl(r.logout_url);
      if (url) window.location.assign(url);
    } catch (e) {
      setSignOutError(e instanceof Error ? e.message : "Sign-out failed");
    } finally {
      setSigningOut(false);
    }
  }

  let who = "Demo operator";
  let role = "Offline demo · synthetic";
  let signIn: "SIGNED_IN" | "SIGNED_OUT" | "UNAVAILABLE" | "OFFLINE" | "CHECKING" | "ERROR" = "OFFLINE";
  if (mode === "connected-sandbox") {
    signIn = auth.status === "error" ? "ERROR" : auth.data ? auth.data.state : "CHECKING";
    if (session) {
      who = sessionDisplayName(session);
      role = `${session.roles.length ? session.roles.join(" · ") : "no roles"} · signed in`;
    } else if (context.status === "ok" && context.data) {
      who = context.data.actor_id;
      role = context.data.roles.length ? context.data.roles.join(" · ") : "no roles";
    } else if (context.status === "error") {
      who = "Operator unavailable";
      role = "context could not load";
    } else {
      who = "Loading operator…";
      role = "sandbox context";
    }
  }

  return (
    <header className="topbar">
      <div className="crumbs">
        <nav aria-label="Breadcrumb">
          <ol>
            <li>BRAIN NEXUS</li>
            {found && <li>{found.group}</li>}
            <li aria-current="page">{title}</li>
          </ol>
        </nav>
        <span className="crumbs-title">{title}</span>
      </div>
      <div className="topbar-right">
        <ModeIndicator mode={mode} />
        {kind ? (
          <span className={`pill ${kind === "super_admin" ? "warn" : ""}`} data-testid="portal-indicator" data-portal={kind} title="From GET /sandbox/v1/portal/me; every page's data is still authorized by the backend">
            {PORTAL_LABEL[kind]}
            {kind !== "super_admin" && portal.data?.tenant_id ? ` · ${portal.data.tenant_id}` : ""}
          </span>
        ) : null}
        <span className={`pill ${h.tone === "idle" ? "" : h.tone}`} data-testid="health-indicator" title="Live result of GET /sandbox/v1/system/health">
          <span className={`dot ${h.tone}`} aria-hidden="true" />
          {h.label}
        </span>
        <div className="profile" data-testid="operator-profile" data-signin={signIn}>
          <span className="avatar" aria-hidden="true">{initials(who)}</span>
          <span className="profile-text">
            <span className="profile-name" style={{ display: "block" }}>{who}</span>
            <span className="profile-role" style={{ display: "block" }}>{role}</span>
          </span>
        </div>
        {session ? (
          <button type="button" className="btn btn-sm" onClick={signOut} disabled={signingOut} data-testid="shell-sign-out" title={signOutError ?? "Revoke this browser session"}>
            {signingOut ? "Signing out…" : "Sign out"}
          </button>
        ) : (
          <Link className="btn btn-sm" href="/session" data-testid="shell-signin-status" title={mode === "offline-demo" ? "Offline Demo Mode has no sign-in" : "Sign-in status and identity provider"}>
            {mode === "offline-demo" ? "Not signed in" : signIn === "UNAVAILABLE" ? "Sign-in unavailable" : "Sign-in status"}
          </Link>
        )}
        {signOutError && (
          <span className="pill bad" role="alert" data-testid="shell-sign-out-error">
            Sign-out failed: {signOutError}
          </span>
        )}
      </div>
    </header>
  );
}
