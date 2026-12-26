"use client";

/** The tabs above pages that belong together (lib/joined.ts, Mission 45). */
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef } from "react";
import { tabsFor } from "../../lib/joined";
import { portalKind, portalNav } from "../../lib/portal";
import { useShellStatus } from "./ShellStatus";

export function PageTabs() {
  const pathname = usePathname() ?? "/";
  const { portal } = useShellStatus();
  const kind = portalKind(portal.status === "ok" ? portal.data : null);
  const t = kind ? tabsFor(portalNav(kind), pathname) : null;
  // on a phone the row is wider than the screen: the open tab is moved into sight, the page itself stays where it is
  const row = useRef<HTMLElement>(null);
  const active = t?.active;
  useEffect(() => {
    const tab = row.current?.querySelector<HTMLElement>("[aria-current]");
    if (row.current && tab) row.current.scrollLeft = tab.offsetLeft - (row.current.clientWidth - tab.offsetWidth) / 2;
  }, [active]);
  // the page of one piece of content is not a tab of the list
  if (!t || (t.active === "/content" && pathname !== "/content")) return null;
  return (
    <nav ref={row} aria-label={t.label} className="page-tabs" data-testid="page-tabs">
      {t.pages.map((p) => (
        <Link key={p.href} href={p.href} aria-current={p.href === t.active ? "page" : undefined}>
          {p.tab}
        </Link>
      ))}
    </nav>
  );
}
