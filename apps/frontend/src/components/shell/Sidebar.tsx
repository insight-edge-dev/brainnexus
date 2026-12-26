"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, type ReactNode } from "react";
import { OUTSIDE_PAGES, PROTOTYPE_VERSION, RELEASE_REF, menuFor } from "../../lib/nav";
import { joinMenu, tabsFor } from "../../lib/joined";
import { PORTAL_LABEL, findPortalNav, portalKind, portalNav } from "../../lib/portal";
import type { NavGroup } from "../../lib/nav";
import { Icon } from "../ui/Icon";
import { summarizeHealth, useShellStatus } from "./ShellStatus";

function Group({ g, open, children }: { g: NavGroup; open: boolean; children: ReactNode }) {
  if (!g.folded) {
    return (
      <div>
        <div className="nav-section" aria-hidden="true">{g.label}</div>
        {children}
      </div>
    );
  }
  return (
    <details className="nav-fold" open={open || undefined}>
      <summary className="nav-section">
        {g.label} <span className="nav-count">{g.items.length}</span>
      </summary>
      {children}
    </details>
  );
}

export function Sidebar() {
  const pathname = usePathname() ?? "/";
  const { mode, dev, health, portal, menuOpen, setMenuOpen } = useShellStatus();
  // Mission 41 lane A: the portal's navigation (Super Admin or Client); unknown portal = the full console. UX only.
  const kind = portalKind(portal.status === "ok" ? portal.data : null);
  const all = menuFor(portalNav(kind), dev);
  // Mission 45: pages about one subject are one entry with tabs above the page. The menu waits until it is known whose it is.
  const waiting = mode === "connected-sandbox" && (portal.status === "loading" || portal.status === "idle");
  const groups = waiting || (!kind && OUTSIDE_PAGES[pathname]) ? [] : kind ? joinMenu(all) : all;
  const active = (kind ? tabsFor(all, pathname)?.pages[0].href : undefined) ?? findPortalNav(kind, pathname)?.entry.href;
  const conn = summarizeHealth(mode, health);
  const connLabel =
    mode === "offline-demo" ? "Offline" : conn.tone === "bad" ? "Disconnected" : conn.tone === "idle" ? "Connecting…" : "Connected";

  const box = useRef<HTMLElement>(null);
  // Narrow screens: the menu lies over the page. Escape closes it, and the focus goes in with it and back out.
  useEffect(() => {
    if (!menuOpen) return;
    const before = document.activeElement as HTMLElement | null;
    (box.current?.querySelector<HTMLElement>('[aria-current="page"]') ?? box.current?.querySelector<HTMLElement>("a"))?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setMenuOpen(false);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      before?.focus();
    };
  }, [menuOpen, setMenuOpen]);

  return (
    <>
    {menuOpen ? <button type="button" className="menu-shade" aria-label="Close the menu" tabIndex={-1} onClick={() => setMenuOpen(false)} /> : null}
    <aside
      ref={box}
      id="app-menu"
      className="sidebar"
      aria-label="Sidebar"
      data-open={menuOpen || undefined}
      onClick={(e) => (e.target as HTMLElement).closest("a") && setMenuOpen(false)}
    >
      <Link href="/" className="brand" aria-label="BRAIN NEXUS — Overview">
        <span className="brand-mark">
          <Icon name="logo" size={22} />
        </span>
        <span className="brand-text">
          <span className="brand-name">BRAIN NEXUS</span>
          <span className="brand-sub">AI Content Intelligence</span>
        </span>
      </Link>
      {kind ? (
        <div className="nav-section" data-testid="portal-label" data-portal={kind}>
          {PORTAL_LABEL[kind]}
        </div>
      ) : null}
      <nav aria-label="Primary" data-portal={kind ?? "console"}>
        {waiting ? <p className="nav-section" role="status">Loading the menu…</p> : null}
        {groups.map((g) => (
          <Group key={g.label} g={g} open={g.items.some((i) => i.href === active)}>
            <ul className="nav-list">
              {g.items.map((item) =>
                item.href ? (
                  <li key={item.label}>
                    <Link
                      href={item.href}
                      className="nav-item"
                      aria-current={active === item.href ? "page" : undefined}
                      title={item.label}
                    >
                      <Icon name={item.icon} />
                      <span className="nav-label">{item.label}</span>
                    </Link>
                  </li>
                ) : (
                  <li key={item.label}>
                    <span className="nav-item is-planned" aria-disabled="true" title={`${item.label} — planned, not built`}>
                      <Icon name={item.icon} />
                      <span className="nav-label">
                        {item.label}
                        <span className="sr-only"> (planned, not available)</span>
                      </span>
                      <span className="nav-tag" aria-hidden="true">Planned</span>
                    </span>
                  </li>
                ),
              )}
            </ul>
          </Group>
        ))}
      </nav>
      {/* what is installed here is for the platform team, not for a client */}
      {kind === "client" || kind === "client_viewer" ? null : (
      <div className="sidebar-foot">
        <div className="sidebar-meta" data-testid="sidebar-meta">
          <div className="sidebar-meta-row">
            <span>Version</span>
            <strong className="mono">{PROTOTYPE_VERSION}</strong>
          </div>
          <div className="sidebar-meta-row">
            <span>Reference</span>
            <strong>{RELEASE_REF}</strong>
          </div>
          <div className="sidebar-meta-row">
            <span>Environment</span>
            <strong>{mode === "offline-demo" ? "Offline demo" : dev ? "Local test" : "Server"}</strong>
          </div>
          <div className="sidebar-meta-row">
            <span>Connection</span>
            <strong className="row" style={{ gap: "0.35rem" }}>
              <span className={`dot ${conn.tone}`} aria-hidden="true" />
              {connLabel}
            </strong>
          </div>
        </div>
      </div>
      )}
    </aside>
    </>
  );
}
