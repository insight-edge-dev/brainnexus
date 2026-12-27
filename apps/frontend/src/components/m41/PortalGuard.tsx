"use client";

/**
 * Mission 41 lane A (operator-approved, beyond RC4: OP-02): the route guard of the two portals. UX only: the backend
 * authorizes every request from the principal.
 *
 * - Anybody of a client on a page of the platform (/platform/..., Mission 45) or about the installation
 *   (lib/portal.isInstallationPage), and a read-only client account on a team page: the page is replaced by the
 *   explanation, so nothing of it is asked for and no control is offered that cannot work.
 * - Somebody of the platform team on a page about the reader's own organization as a client (its plan, its data): the
 *   explanation, with the way to the clients.
 *
 * Unknown portal (offline, loading, an older backend) renders every page as before.
 */
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { PORTAL_LABEL, isClientOnlyPage, isInstallationPage, isPlatformRoute, portalKind, routeBlock } from "../../lib/portal";
import { useShellStatus } from "../shell/ShellStatus";
import { Icon } from "../ui/Icon";
import { LoadingState } from "../ui/primitives";

export function PortalGuard({ children }: { children: ReactNode }) {
  const pathname = usePathname() ?? "/";
  const { mode, portal } = useShellStatus();
  const kind = portalKind(portal.status === "ok" ? portal.data : null);
  const reason = routeBlock(kind, pathname);
  // Such a page asks for nothing until it is known whose portal this is.
  if (mode === "connected-sandbox" && (portal.status === "loading" || portal.status === "idle") && (isPlatformRoute(pathname) || isInstallationPage(pathname) || isClientOnlyPage(pathname))) return <LoadingState label="Loading…" />;
  if (!reason || !kind) return <>{children}</>;
  return (
    <div className="stack" data-testid="portal-guard" data-portal={kind} data-mode="block">
      <div className="page-head">
        <div>
          <div className="eyebrow">{PORTAL_LABEL[kind]}</div>
          <h1>Not part of this portal</h1>
        </div>
      </div>
      <div className="notice warn" role="status">
        <Icon name="lock" size={16} />
        <div>
          <strong>{reason}</strong>{" "}
          {kind === "super_admin" ? <><Link href="/platform/clients">Clients</Link>{" · "}</> : null}
          <Link href="/">Back to the overview</Link>
        </div>
      </div>
    </div>
  );
}
