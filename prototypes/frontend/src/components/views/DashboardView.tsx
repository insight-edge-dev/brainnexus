"use client";

import type { ApiMode } from "../../lib/mode";
import { ScopeSwitcher } from "../ScopeSwitcher";
import { SyntheticLabel } from "../SyntheticLabel";
import { ConnectionError } from "../ConnectionError";
import { sandboxApi } from "../../lib/sandbox-client";
import { useRetryAll, useSandbox } from "../../lib/use-sandbox";
import { validateScope } from "../../contracts/validate";
import { APPROVAL_QUEUE, PLATFORM_ROWS, SAFETY } from "../../mock/data";

function OfflineDashboard() {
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
            ok · backend-prototype (mock) · API mode offline-demo <SyntheticLabel />
          </dd>
          <dt>Client Studio</dt>
          <dd>Separate product; not part of this console (ADR-0019, PROPOSED)</dd>
        </dl>
      </section>
    </>
  );
}

function ConnectedDashboard() {
  const health = useSandbox<Awaited<ReturnType<typeof sandboxApi.systemHealth>>>("connected-sandbox", sandboxApi.systemHealth);
  const ctx = useSandbox<Awaited<ReturnType<typeof sandboxApi.context>>>("connected-sandbox", sandboxApi.context);
  const brands = useSandbox<Awaited<ReturnType<typeof sandboxApi.brands>>>("connected-sandbox", sandboxApi.brands);
  const approvals = useSandbox<Awaited<ReturnType<typeof sandboxApi.approvals>>>("connected-sandbox", sandboxApi.approvals);
  const retryAll = useRetryAll(health.retry, ctx.retry, brands.retry, approvals.retry);

  const states = [health, ctx, brands, approvals];
  const loading = states.some((s) => s.state.status === "loading" || s.state.status === "idle");
  const failed = states.find((s) => s.state.status === "error");
  if (failed?.state.error) {
    return (
      <>
        <h1>Operator dashboard</h1>
        <ConnectionError error={failed.state.error} onRetry={retryAll} />
      </>
    );
  }
  if (loading || !health.state.data || !ctx.state.data || !brands.state.data || !approvals.state.data) {
    return (
      <>
        <h1>Operator dashboard</h1>
        <p role="status" data-testid="loading-state">Loading connected sandbox data…</p>
      </>
    );
  }
  const h = health.state.data;
  const c = ctx.state.data;
  const b = brands.state.data;
  const a = approvals.state.data;
  const scopeResults = c.scopes.map((s) => validateScope(s));
  const scopesValid = scopeResults.every((r) => r.ok);
  const pending = a.items.filter((i) => i.decision === "PENDING").length;

  return (
    <>
      <h1>Operator dashboard</h1>
      <section aria-labelledby="connected-summary-heading">
        <h2 id="connected-summary-heading">
          Summary <SyntheticLabel />
        </h2>
        <dl>
          <dt>Data source</dt>
          <dd data-testid="connected-mode-label">Connected Sandbox Mode — local FastAPI backend (synthetic data, mock AI providers)</dd>
          <dt>Actor</dt>
          <dd data-testid="actor-context">
            {c.actor_id} · roles: {c.roles.length ? c.roles.join(", ") : "none"}
          </dd>
          <dt>Allowed scopes</dt>
          <dd data-testid="scope-validation">
            {c.scopes.length} scope(s) · scope validation: {scopesValid ? "PASSED" : "FAILED"}
            <ul>
              {c.scopes.map((s) => (
                <li key={`${s.tenant_id}:${s.brand_id ?? "-"}:${s.property_id ?? "-"}`}>
                  <code>{JSON.stringify(s)}</code>
                </li>
              ))}
            </ul>
          </dd>
          <dt>Brands in scope</dt>
          <dd data-testid="brand-list">
            {b.items.length === 0
              ? "No brands in scope (empty state)."
              : b.items.map((x) => `${x.name} (${x.brand_id}) · memory items: ${x.memory_item_count}`).join(" · ")}
          </dd>
          <dt>Approvals waiting</dt>
          <dd data-testid="approvals-waiting">
            {pending} pending of {a.items.length} loaded (synthetic sandbox approvals)
          </dd>
          <dt>Spend cap</dt>
          <dd>
            {h.spend_cap_minor} INR — all real provider calls denied
          </dd>
          <dt>Backend health</dt>
          <dd data-testid="backend-health">
            {h.status} · database {h.database} · Temporal {h.temporal} · object store {h.objectstore}
          </dd>
          <dt>Safety flags</dt>
          <dd>
            production {h.production} · live publishing {String(h.live_publishing)} · paid usage {String(h.paid_usage)}
          </dd>
          <dt>Website / website builder</dt>
          <dd>Pending owner decision (not built)</dd>
          <dt>Client Studio</dt>
          <dd>Separate product; not part of this console (ADR-0019, PROPOSED)</dd>
        </dl>
      </section>
    </>
  );
}

export function DashboardView({ mode }: { mode: ApiMode }) {
  return mode === "offline-demo" ? <OfflineDashboard /> : <ConnectedDashboard />;
}
