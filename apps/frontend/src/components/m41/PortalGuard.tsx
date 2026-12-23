"use client";

/**
 * Mission 41 lane A (operator-approved, beyond RC4: OP-02): the route guard of the two portals. UX only: a console
 * page outside the principal's portal explains where it belongs instead of rendering controls the backend refuses.
 * Unknown portal (offline, loading, an older backend) renders every page as before.
 */
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { PORTAL_LABEL, portalKind, routeBlock } from "../../lib/portal";
import { useShellStatus } from "../shell/ShellStatus";
import { Icon } from "../ui/Icon";

export function PortalGuard({ children }: { children: ReactNode }) {
  const pathname = usePathname() ?? "/";
  const { portal } = useShellStatus();
  const kind = portalKind(portal.status === "ok" ? portal.data : null);
  const reason = routeBlock(kind, pathname);
  if (!reason || !kind) return <>{children}</>;
  return (
    <div className="stack" data-testid="portal-guard" data-portal={kind}>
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
