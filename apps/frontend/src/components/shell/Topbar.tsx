"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { authApi, safeIdpUrl } from "../../lib/auth-client";
import { rolesText } from "../../lib/role-names";
import { sessionDisplayName } from "../../lib/session-reader";
import { OUTSIDE_PAGES } from "../../lib/nav";
import { PORTAL_LABEL, findPortalNav, portalKind } from "../../lib/portal";
import { ModeIndicator } from "../ModeIndicator";
import { Icon } from "../ui/Icon";
import { summarizeHealth, useShellStatus } from "./ShellStatus";

function initials(id: string): string {
  const parts = id.split(/[-_\s]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "") + (parts[1]?.[0] ?? "")).toUpperCase() || "OP";
}

export function Topbar() {
  const pathname = usePathname() ?? "/";
  const { mode, health, context, auth, refreshAuth, portal, menuOpen, setMenuOpen } = useShellStatus();
  const kind = portalKind(portal.status === "ok" ? portal.data : null);
  const found = findPortalNav(kind, pathname);
  const title = found?.entry.label ?? OUTSIDE_PAGES[pathname] ?? "Not found";
  useEffect(() => {
    if (title !== "Not found") document.title = `${title} · Brain Nexus`; // the browser tab and a screen reader name the page
  }, [title]);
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
  let role = "Offline demo · test data";
  let signIn: "SIGNED_IN" | "SIGNED_OUT" | "UNAVAILABLE" | "OFFLINE" | "CHECKING" | "ERROR" = "OFFLINE";
  if (mode === "connected-sandbox") {
    signIn = auth.status === "error" ? "ERROR" : auth.data ? auth.data.state : "CHECKING";
    if (session) {
      who = sessionDisplayName(session);
      role = rolesText(session.roles);
    } else if (context.status === "ok" && context.data) {
      who = context.data.actor_id;
      role = rolesText(context.data.roles);
    } else if (context.status === "error") {
      who = "Not known";
      role = "account could not be read";
    } else {
      who = "Loading…";
      role = "";
    }
  }

  return (
    <header className="topbar">
      <button type="button" className="btn btn-sm menu-button" aria-expanded={menuOpen} aria-controls="app-menu" onClick={() => setMenuOpen(!menuOpen)} data-testid="menu-button">
        <Icon name="menu" size={18} /> Menu
      </button>
      <div className="crumbs">
        <nav aria-label="Breadcrumb">
          <ol>
            {found && <li>{found.group}</li>}
            <li aria-current="page">{title}</li>
          </ol>
        </nav>
        <span className="crumbs-title">{title}</span>
      </div>
      <div className="topbar-right">
        <ModeIndicator mode={mode} />
        {kind ? (
          <span className={`pill ${kind === "super_admin" ? "warn" : ""}`} data-testid="portal-indicator" data-portal={kind} title="What you see here depends on your account">
            {PORTAL_LABEL[kind]}
            {kind !== "super_admin" && portal.data?.tenant_id ? ` · ${portal.data.tenant_id}` : ""}
          </span>
        ) : null}
        <span className={`pill ${h.tone === "idle" ? "" : h.tone}`} data-testid="health-indicator" title="Read from the running services a moment ago">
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
          <button type="button" className="btn btn-sm" onClick={signOut} disabled={signingOut} data-testid="shell-sign-out" title={signOutError ?? "End your session in this browser"}>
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
