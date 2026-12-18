import { SAFETY } from "../mock/data";

/** Global safety posture. Rendered in the layout so it is present on every page. */
export function SafetyBanner() {
  return (
    <section className="safety-banner" aria-label="Safety status" data-testid="safety-banner">
      <ul>
        <li>Production <strong>{SAFETY.production}</strong></li>
        <li>Live publishing <strong>{SAFETY.live_publishing}</strong></li>
        <li>Paid usage <strong>{SAFETY.paid_usage}</strong></li>
        <li>Spend cap <strong>{SAFETY.spend_cap}</strong></li>
      </ul>
    </section>
  );
}
