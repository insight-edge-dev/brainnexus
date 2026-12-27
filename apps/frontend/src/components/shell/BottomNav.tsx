"use client";

/** The menu on a phone (Mission 45): the four areas used most, and "More" with everything. The console without a known account has only the menu. */
import Link from "next/link";
import { usePathname } from "next/navigation";
import { areaAt, areasFor, barOf, viewOf } from "../../lib/areas";
import { OUTSIDE_PAGES, menuFor } from "../../lib/nav";
import { portalKind, portalNav } from "../../lib/portal";
import { Icon } from "../ui/Icon";
import { useShellStatus } from "./ShellStatus";

export function BottomNav() {
  const pathname = usePathname() ?? "/";
  const { dev, portal, menuOpen, setMenuOpen } = useShellStatus();
  const me = portal.status === "ok" ? portal.data : null;
  const view = viewOf(me);
  const nav = menuFor(portalNav(portalKind(me)), dev);
  const areas = view ? areasFor(view, nav) : [];
  const here = areaAt(areas, nav, pathname)?.area.id;
  const bar = barOf(areas);
  if (!view && OUTSIDE_PAGES[pathname]) return null; // somebody from outside has no menu
  return (
    <nav className="bottom-nav" aria-label="Main areas" data-testid="bottom-nav">
      {bar.map((a) => (
        <Link key={a.id} href={a.items[0].href!} aria-current={a.id === here ? "true" : undefined}>
          <Icon name={a.icon} size={20} />
          {a.label}
        </Link>
      ))}
      {view ? null : (
        <Link href="/" aria-current={pathname === "/" ? "true" : undefined}>
          <Icon name="overview" size={20} />
          Overview
        </Link>
      )}
      <button type="button" aria-current={here && !bar.some((a) => a.id === here) ? "true" : undefined} aria-expanded={menuOpen} aria-controls="app-menu" onClick={() => setMenuOpen(!menuOpen)} data-testid="menu-button">
        <Icon name="menu" size={20} />
        {view ? "More" : "Menu"}
      </button>
    </nav>
  );
}
