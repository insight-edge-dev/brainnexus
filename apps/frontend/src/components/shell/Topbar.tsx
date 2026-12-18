"use client";

import { usePathname } from "next/navigation";
import { findNav } from "../../lib/nav";
import { ModeIndicator } from "../ModeIndicator";
import { summarizeHealth, useShellStatus } from "./ShellStatus";

function initials(id: string): string {
  const parts = id.split(/[-_\s]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "") + (parts[1]?.[0] ?? "")).toUpperCase() || "OP";
}

export function Topbar() {
  const pathname = usePathname() ?? "/";
  const found = findNav(pathname);
  const title = found?.entry.label ?? "Not found";
  const { mode, health, context } = useShellStatus();
  const h = summarizeHealth(mode, health);

  let who = "Demo operator";
  let role = "Offline demo · synthetic";
  if (mode === "connected-sandbox") {
    if (context.status === "ok" && context.data) {
      who = context.data.actor_id;
      role = context.data.roles.length ? context.data.roles.join(" · ") : "no roles";
    } else if (context.status === "error") {
      who = "Operator unavailable";
      role = "context could not load";
    } else {
      who = "Loading operator…";
      role = "sandbox context";
    }
  }

  return (
    <header className="topbar">
      <div className="crumbs">
        <nav aria-label="Breadcrumb">
          <ol>
            <li>BRAIN NEXUS</li>
            {found && <li>{found.group}</li>}
            <li aria-current="page">{title}</li>
          </ol>
        </nav>
        <span className="crumbs-title">{title}</span>
      </div>
      <div className="topbar-right">
        <ModeIndicator mode={mode} />
        <span className={`pill ${h.tone === "idle" ? "" : h.tone}`} data-testid="health-indicator" title="Live result of GET /sandbox/v1/system/health">
          <span className={`dot ${h.tone}`} aria-hidden="true" />
          {h.label}
        </span>
        <div className="profile" data-testid="operator-profile">
          <span className="avatar" aria-hidden="true">{initials(who)}</span>
          <span className="profile-text">
            <span className="profile-name" style={{ display: "block" }}>{who}</span>
            <span className="profile-role" style={{ display: "block" }}>{role}</span>
          </span>
        </div>
      </div>
    </header>
  );
}
