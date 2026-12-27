"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, type ReactNode } from "react";
import { OUTSIDE_PAGES, PROTOTYPE_VERSION, RELEASE_REF, menuFor } from "../../lib/nav";
import { areaAt, areasFor, viewKind, viewOf, type Area } from "../../lib/areas";
import { findPortalNav, portalKind, portalNav } from "../../lib/portal";
import { formatUtc } from "../../lib/format";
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

/** The short menu: one entry per area; the open area shows its pages below its name. */
function Areas({ areas, active }: { areas: Area[]; active: { area: Area; href: string } | null }) {
  return (
    <ul className="nav-list">
      {areas.map((a) => {
        const here = active?.area.id === a.id;
        const pages = a.items.filter((i, n) => n > 0 || i.label !== a.label); // the area itself opens a first page of the same name
        return (
          <li key={a.id} data-area={a.id}>
            <Link href={a.items[0].href!} className="nav-item" data-open={here || undefined} aria-current={here && active.href === a.items[0].href ? "page" : undefined}>
              <Icon name={a.icon} />
              <span className="nav-label">{a.label}</span>
            </Link>
            {pages.length > 0 && a.items.length > 1 ? (
              <ul className="nav-sub" data-open={here || undefined} aria-label={`Pages of ${a.label}`}>
                {pages.map((i) => (
                  <li key={i.href}>
                    <Link href={i.href!} aria-current={here && active.href === i.href ? "page" : undefined}>{i.label}</Link>
                  </li>
                ))}
              </ul>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}

/** The build the server runs, as the server says; a version is never made up. */
function Build() {
  const { mode, context } = useShellStatus();
  if (mode === "offline-demo") return <strong className="mono">{PROTOTYPE_VERSION}</strong>;
  const b = context.data?.build;
  if (!b?.commit) return <strong data-testid="build" data-source={b?.source ?? "unknown"}>{context.status === "loading" ? "…" : "not reported"}</strong>;
  return (
    <strong data-testid="build" data-source={b.source} title={`${b.source === "release" ? "From the release manifest" : "From the working copy on this computer"}${b.built_at ? `, ${formatUtc(b.built_at)}` : ""}${b.changed ? "; files were changed after this commit" : ""}`}>
      <span className="mono">{b.commit}</span>{" "}
      {b.built_at ? <span className="cell-sub">{formatUtc(b.built_at).split(",")[0]}{b.changed ? ", with changes" : ""}</span> : null}
    </strong>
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
  const view = viewOf(portal.status === "ok" ? portal.data : null);
  const areas = view ? areasFor(view, all) : [];
  const active = findPortalNav(kind, pathname)?.entry.href;
  const conn = summarizeHealth(mode, health);
  const connLabel =
    mode === "offline-demo" ? "Offline" : conn.tone === "bad" ? "Disconnected" : conn.tone === "idle" ? "Connecting…" : "Connected";

  const box = useRef<HTMLElement>(null);
  // Narrow screens: the menu lies over the page. Escape closes it, and the focus goes in with it and back out.
  useEffect(() => {
    if (!menuOpen) return;
    const before = document.activeElement as HTMLElement | null;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setMenuOpen(false);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      before?.focus();
    };
  }, [menuOpen, setMenuOpen]);
  // the menu may be opened before it is known whose it is: the focus goes in as soon as there is an entry
  useEffect(() => {
    if (!menuOpen || waiting || box.current?.contains(document.activeElement)) return;
    (box.current?.querySelector<HTMLElement>('[aria-current="page"]') ?? box.current?.querySelector<HTMLElement>("a"))?.focus();
  }, [menuOpen, waiting]);

  // the open page stays in sight when the menu is longer than the window
  useEffect(() => {
    const list = box.current?.querySelector<HTMLElement>("nav"), here = list?.querySelector<HTMLElement>('[aria-current="page"]');
    if (!list || !here || list.scrollHeight <= list.clientHeight) return;
    const a = list.getBoundingClientRect(), b = here.getBoundingClientRect();
    if (b.top < a.top || b.bottom > a.bottom) list.scrollTop += b.top - a.top - (a.height - b.height) / 2;
  }, [pathname, waiting]);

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
      {kind && view ? (
        <p className="nav-section" data-testid="portal-label" data-portal={kind} data-view={view}>
          {viewKind(view, kind)}
        </p>
      ) : null}
      <nav aria-label="Primary" data-portal={kind ?? "console"}>
        {waiting ? <p className="nav-section" role="status">Loading the menu…</p> : null}
        {view ? <Areas areas={areas} active={areaAt(areas, all, pathname)} /> : null}
        {(waiting || view || OUTSIDE_PAGES[pathname] ? [] : all).map((g) => (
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
            <Build />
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
