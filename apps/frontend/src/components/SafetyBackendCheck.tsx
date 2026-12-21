"use client";

/**
 * Home lane E: the safety banner's values are the console's fixed governance policy. In Connected Sandbox Mode this
 * pill states whether GET /system/health agrees with that policy, field by field; a field the backend left out is
 * listed as not reported, never as confirmed. Offline it says the values are policy only.
 */
import { SAFETY } from "../mock/data";
import { flagText } from "../lib/reported";
import { useShellStatus } from "./shell/ShellStatus";

export function compareSafety(h: { production?: string | null; live_publishing?: boolean | null; paid_usage?: boolean | null; spend_cap_minor?: number | null }) {
  const rows: { name: string; policy: string; reported: string | null }[] = [
    { name: "production", policy: SAFETY.production, reported: h.production ?? null },
    { name: "live publishing", policy: SAFETY.live_publishing, reported: h.live_publishing == null ? null : flagText(h.live_publishing) },
    { name: "paid usage", policy: SAFETY.paid_usage, reported: h.paid_usage == null ? null : flagText(h.paid_usage) },
    { name: "spend cap", policy: String(SAFETY.spend_cap), reported: h.spend_cap_minor == null ? null : String(h.spend_cap_minor / 100) },
  ];
  return {
    mismatched: rows.filter((r) => r.reported !== null && r.reported !== r.policy),
    missing: rows.filter((r) => r.reported === null),
  };
}

export function SafetyBackendCheck() {
  const { mode, health } = useShellStatus();
  if (mode === "offline-demo") {
    return (
      <li className="safety-pill is-info" data-testid="safety-backend-check" data-state="POLICY_ONLY">
        Policy values · backend not connected
      </li>
    );
  }
  if (health.status === "error") {
    return (
      <li className="safety-pill is-hold" data-testid="safety-backend-check" data-state="UNVERIFIED">
        Backend unreachable · policy not verified
      </li>
    );
  }
  if (!health.data) {
    return (
      <li className="safety-pill is-info" data-testid="safety-backend-check" data-state="CHECKING">
        Checking backend…
      </li>
    );
  }
  const { mismatched, missing } = compareSafety(health.data);
  if (mismatched.length > 0) {
    return (
      <li className="safety-pill is-hold" data-testid="safety-backend-check" data-state="MISMATCH" role="alert">
        Backend reports {mismatched.map((m) => `${m.name} ${m.reported}`).join(", ")} (policy differs)
      </li>
    );
  }
  if (missing.length > 0) {
    return (
      <li className="safety-pill is-hold" data-testid="safety-backend-check" data-state="PARTIAL">
        Backend confirms some flags; {missing.map((m) => m.name).join(", ")} not reported
      </li>
    );
  }
  return (
    <li className="safety-pill is-info" data-testid="safety-backend-check" data-state="CONFIRMED">
      Backend confirms all four
    </li>
  );
}
