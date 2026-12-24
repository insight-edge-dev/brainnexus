"use client";

/**
 * Mission 41 lane A (operator-approved, beyond RC4: OP-02): the route guard of the two portals. UX only: the backend
 * authorizes every request from the principal.
 *
 * - Any client principal on a Super Admin page: an explanation above the page, and the page itself still renders, so
 *   it shows the backend's own refusal (403: PLATFORM_ADMIN_REQUIRED for the team, FORBIDDEN for a read-only account)
 *   rather than a frontend claim.
 * - A read-only client account on a team page: the page is replaced by the explanation (its endpoints refuse a
 *   client principal outright, so rendering its controls would offer actions that cannot work).
 *
 * Unknown portal (offline, loading, an older backend) renders every page as before.
 */
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { PORTAL_LABEL, isPlatformRoute, portalKind, routeBlock } from "../../lib/portal";
import { useShellStatus } from "../shell/ShellStatus";
import { Icon } from "../ui/Icon";

export function PortalGuard({ children }: { children: ReactNode }) {
  const pathname = usePathname() ?? "/";
  const { portal } = useShellStatus();
  const kind = portalKind(portal.status === "ok" ? portal.data : null);
  const reason = routeBlock(kind, pathname);
  if (!reason || !kind || kind !== "client_viewer" || isPlatformRoute(pathname)) {
    // One tree shape whether or not the explanation shows, so the page is never remounted when the portal loads.
    const banner =
      reason && kind ? (
        <div className="notice warn" role="status" data-testid="portal-guard" data-portal={kind} data-mode="explain" style={{ marginBottom: "1rem" }}>
          <Icon name="lock" size={16} />
          <div>
            <strong>Not part of the {PORTAL_LABEL[kind].toLowerCase()}.</strong> {reason} The page below shows the backend&apos;s answer.{" "}
            <Link href="/">Back to the overview</Link>
          </div>
        </div>
      ) : null;
    return (
      <>
        {banner}
        {children}
      </>
    );
  }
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
          <strong>{reason}</strong> The navigation only reflects this; the backend authorizes every request.{" "}
          <Link href="/">Back to the overview</Link>
        </div>
      </div>
    </div>
  );
}
