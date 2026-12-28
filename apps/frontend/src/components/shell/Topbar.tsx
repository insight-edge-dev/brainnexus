"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { authApi, safeIdpUrl } from "../../lib/auth-client";
import { forgetAll } from "../../lib/kept";
import { rolesText } from "../../lib/role-names";
import { sessionDisplayName } from "../../lib/session-reader";
import { OUTSIDE_PAGES } from "../../lib/nav";
import { findPortalNav, portalKind } from "../../lib/portal";
import { ModeIndicator } from "../ModeIndicator";
import { Icon } from "../ui/Icon";
import { LookBrand, useLook } from "./Look";
import { QuickFind } from "./QuickFind";
import { useShellStatus } from "./ShellStatus";
import { StateBox } from "./StateBox";

function initials(id: string): string {
  const parts = id.split(/[-_\s]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "") + (parts[1]?.[0] ?? "")).toUpperCase() || "OP";
}

export function Topbar() {
  const pathname = usePathname() ?? "/";
  const { mode, context, auth, refreshAuth, shown } = useShellStatus();
  const kind = portalKind(shown.portal);
  const look = useLook();
  const found = findPortalNav(kind, pathname);
  const title = found?.entry.label ?? OUTSIDE_PAGES[pathname] ?? "Not found";
  const [signingOut, setSigningOut] = useState(false);
  const [signOutError, setSignOutError] = useState<string | null>(null);
  const session = auth.status === "ok" && auth.data?.state === "SIGNED_IN" ? auth.data.session : null;

  /** Real POST /auth/v1/logout (revokes the server session); then re-reads the session. */
  async function signOut() {
    setSigningOut(true);
    setSignOutError(null);
    try {
      const r = await authApi.logout();
      forgetAll();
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
    } else if (signIn === "CHECKING" && shown.who) {
      who = shown.who.name;
      role = shown.who.role;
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
      {/* the browser tab and a screen reader name the open page */}
      <title>{`${title} · ${look?.name ?? "Brain Nexus"}`}</title>
      <Link href="/" className="brand">
        {look ? <LookBrand look={look} /> : (
          <>
            <span className="brand-mark">
              <Icon name="logo" size={21} />
            </span>
            <span className="brand-text">
              <span className="brand-name">BRAIN NEXUS</span>
              <span className="brand-sub">Synapse OS</span>
              <span className="sr-only">, to the overview</span>
            </span>
          </>
        )}
      </Link>
      {!kind && OUTSIDE_PAGES[pathname] ? null : <QuickFind />}
      <div className="topbar-right">
        <ModeIndicator mode={mode} />
        <StateBox />
        {shown.nobody ? null : <div className="profile" data-testid="operator-profile" data-signin={signIn}>
          <span className="avatar" aria-hidden="true">{initials(who)}</span>
          <span className="profile-text">
            <span className="profile-name" style={{ display: "block" }}>{who}</span>
            <span className="profile-role" style={{ display: "block" }}>{role}</span>
          </span>
        </div>}
        {signIn === "CHECKING" && shown.who ? (
          <button type="button" className="btn btn-sm" disabled title="Your session is being checked">Sign out</button>
        ) : session ? (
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
