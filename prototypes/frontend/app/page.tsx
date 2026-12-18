import { ScopeSwitcher } from "../src/components/ScopeSwitcher";
import { SyntheticLabel } from "../src/components/SyntheticLabel";
import { apiMode, createApiClient } from "../src/lib/api";
import { APPROVAL_QUEUE, PLATFORM_ROWS, SAFETY } from "../src/mock/data";

export const dynamic = "force-dynamic";

export default async function DashboardPage() {
  const health = await createApiClient({ mode: apiMode() }).healthz();
  const planned = PLATFORM_ROWS.filter((r) => r.state === "PLANNING_SCOPE_LIVE_OFF").length;
  return (
    <>
      <h1>Operator dashboard</h1>
      <ScopeSwitcher />
      <section aria-labelledby="summary-heading">
        <h2 id="summary-heading">
          Summary <SyntheticLabel />
        </h2>
        <dl>
          <dt>Planning scope</dt>
          <dd>Premium · 7 WhatsApp + 3 YouTube channels ({planned} rows) · all other platforms OFF</dd>
          <dt>Website / website builder</dt>
          <dd>Pending owner decision (not built)</dd>
          <dt>Approvals waiting</dt>
          <dd>{APPROVAL_QUEUE.length} (mock)</dd>
          <dt>Spend cap</dt>
          <dd>{SAFETY.spend_cap} — all real provider calls denied</dd>
          <dt>Backend health</dt>
          <dd>
            {health.status} · {health.service} · API mode {apiMode()} {health.synthetic && <SyntheticLabel />}
          </dd>
          <dt>Client Studio</dt>
          <dd>Separate product; not part of this console (ADR-0019, PROPOSED)</dd>
        </dl>
      </section>
    </>
  );
}
