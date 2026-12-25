import type { ApiMode } from "../lib/mode";
import { SAFETY } from "../mock/data";
import { Icon } from "./ui/Icon";
import { SafetyBackendCheck } from "./SafetyBackendCheck";

/**
 * Global safety posture. Rendered in the layout so it is present on every page.
 * Values are fixed policy constants, not configurable from the UI; SafetyBackendCheck states whether the backend agrees.
 */
export function SafetyBanner({ mode }: { mode: ApiMode }) {
  return (
    <section className="safety-strip" aria-label="Safety status" data-testid="safety-banner">
      <span className="safety-strip-label" aria-hidden="true">
        <Icon name="shield" size={13} /> Safety
      </span>
      <ul>
        <li className="safety-pill is-hold">Production <strong>{SAFETY.production}</strong></li>
        <li className="safety-pill is-off">Live publishing <strong>{SAFETY.live_publishing}</strong></li>
        <li className="safety-pill is-off">Paid usage <strong>{SAFETY.paid_usage}</strong></li>
        <li className="safety-pill is-off">Spend cap <strong>₹{SAFETY.spend_cap}</strong></li>
        {/* only the demo is synthetic as a whole; in the sandbox each file carries its own status (MediaBadge) */}
        <li className="safety-pill is-info">{mode === "offline-demo" ? <><strong>Synthetic</strong> data</> : <>Test files marked <strong>TEST FIXTURE</strong></>}</li>
        <li className="safety-pill is-info"><strong>Sandbox</strong> prototype</li>
        <SafetyBackendCheck />
      </ul>
    </section>
  );
}
