"use client";

/**
 * One calm element for the state of the system (Mission 45). It shows the worst that is known: a service that does not
 * answer, a safety setting that differs, an open incident, a watchdog nobody hears. It opens to the details.
 */
import Link from "next/link";
import { useState } from "react";
import { flagText } from "../../lib/reported";
import { Spent, useStoredSpend } from "../m45/commercial/StoredSpend";
import { SafetyBackendCheck, compareSafety } from "../SafetyBackendCheck";
import { WATCHDOG_MEANS, incidentsText } from "../../lib/watchdog-words";
import { summarizeHealth, useShellStatus, wholeState } from "./ShellStatus";

/** Asked only when the box is open, and only for a Super Admin: what real orders cost, from their own records. */
function SpentSoFar() {
  const { mode } = useShellStatus();
  return <li data-testid="state-spent">Spent on real orders in 12 months <strong><Spent s={useStoredSpend(mode)} /></strong> · <Link href="/platform/commercial/costs">Costs</Link></li>;
}

export function StateBox() {
  const { mode, health, watch, portal } = useShellStatus();
  const [open, setOpen] = useState<boolean | null>(null);
  if (mode === "offline-demo") return null; // the demo says so in its own line on every page
  const c = health.data ? compareSafety(health.data) : null;
  const differs = !!c && c.mismatched.length > 0;
  const team = portal.data?.portal === "super_admin";
  const { tone, label } = wholeState(mode, health, team, watch, differs);
  const w = watch.data?.available ? watch.data.data : null;
  const incidents = w?.open_incidents ?? [];
  return (
    <details className="state-box" open={open ?? differs} data-testid="safety-banner">
      <summary className={`pill ${tone === "idle" ? "" : tone}`} data-testid="health-indicator" onClick={(e) => { e.preventDefault(); setOpen(!(open ?? differs)); }}>
        <span className={`dot ${tone}`} aria-hidden="true" />
        <span className="state-word">{label}</span>
        {/* a phone has room for the number only; the words are still read out */}
        {tone === "bad" || tone === "warn" ? <span className="state-count" aria-hidden="true">{/^\d+/.exec(label)?.[0] ?? "!"}</span> : null}
      </summary>
      <div className="state-panel" role="group" aria-label="State of the system and safety settings">
        <ul>
          <li>Services <strong>{summarizeHealth(mode, health).label.toLowerCase()}</strong></li>
          {team ? (
            <li data-testid="state-incidents">
              {w?.status === "OK" ? <>Watchdog: <strong>{incidents.length ? incidentsText(incidents) : "no open incident"}</strong></> : <>Incidents <strong>not known</strong>: the watchdog gives no current state</>} · <Link href="/health">System health</Link>
              {incidents.length ? <div className="small" data-testid="state-meaning">{WATCHDOG_MEANS}</div> : null}
            </li>
          ) : null}
          <li>Automatic publishing <strong>{flagText(health.data?.live_publishing).toLowerCase()}</strong></li>
          <li>Paid AI services <strong>{flagText(health.data?.paid_usage).toLowerCase()}</strong> unless a person approves them</li>
          {team && (open ?? differs) ? <SpentSoFar /> : null}
          <li>Every file says whether it is a <strong>TEST FIXTURE</strong> or <strong>REAL AI GENERATED</strong></li>
          <SafetyBackendCheck />
        </ul>
      </div>
    </details>
  );
}
