"use client";

/**
 * One calm element for the state of the system (Mission 45): green while the services answer and the safety settings are
 * as fixed. It opens to the details. A difference is said in the element itself and opens it by itself.
 */
import { useState } from "react";
import { SAFETY } from "../../mock/data";
import { SafetyBackendCheck, compareSafety } from "../SafetyBackendCheck";
import { summarizeHealth, useShellStatus } from "./ShellStatus";

export function StateBox() {
  const { mode, health } = useShellStatus();
  const [open, setOpen] = useState<boolean | null>(null);
  if (mode === "offline-demo") return null; // the demo says so in its own line on every page
  const h = summarizeHealth(mode, health);
  const c = health.data ? compareSafety(health.data) : null;
  const differs = !!c && c.mismatched.length > 0;
  const tone = differs ? "bad" : h.tone;
  return (
    <details className="state-box" open={open ?? differs} data-testid="safety-banner">
      <summary className={`pill ${tone === "idle" ? "" : tone}`} data-testid="health-indicator" onClick={(e) => { e.preventDefault(); setOpen(!(open ?? differs)); }}>
        <span className={`dot ${tone}`} aria-hidden="true" />
        <span className="state-word">{differs ? "Safety setting differs" : h.label}</span>
      </summary>
      <div className="state-panel" role="group" aria-label="State of the system and safety settings">
        <ul>
          <li>Automatic publishing <strong>{SAFETY.live_publishing.toLowerCase()}</strong></li>
          <li>Paid AI services <strong>{SAFETY.paid_usage.toLowerCase()}</strong> unless a person approves them</li>
          <li>Every file says whether it is a <strong>TEST FIXTURE</strong> or <strong>REAL AI GENERATED</strong></li>
          <SafetyBackendCheck />
        </ul>
      </div>
    </details>
  );
}
