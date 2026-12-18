"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { NAV_GROUPS, PROTOTYPE_VERSION, RELEASE_REF, findNav } from "../../lib/nav";
import { Icon } from "../ui/Icon";
import { summarizeHealth, useShellStatus } from "./ShellStatus";

export function Sidebar() {
  const pathname = usePathname() ?? "/";
  const active = findNav(pathname)?.entry.href;
  const { mode, health } = useShellStatus();
  const conn = summarizeHealth(mode, health);
  const connLabel =
    mode === "offline-demo" ? "Offline" : conn.tone === "bad" ? "Disconnected" : conn.tone === "idle" ? "Connecting…" : "Connected";

  return (
    <aside className="sidebar" aria-label="Sidebar">
      <Link href="/" className="brand" aria-label="BRAIN NEXUS — Overview">
        <span className="brand-mark">
          <Icon name="logo" size={22} />
        </span>
        <span className="brand-text">
          <span className="brand-name">BRAIN NEXUS</span>
          <span className="brand-sub">AI Content Intelligence</span>
        </span>
      </Link>
      <nav aria-label="Primary">
        {NAV_GROUPS.map((g) => (
          <div key={g.label}>
            <div className="nav-section" aria-hidden="true">{g.label}</div>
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
          </div>
        ))}
      </nav>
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
            <strong>{mode === "offline-demo" ? "Offline demo" : "Local sandbox"}</strong>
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
    </aside>
  );
}
