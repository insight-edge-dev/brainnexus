"use client";

import { useId, useMemo, useState } from "react";
import type { Scope } from "../contracts/types";
import { validateScope } from "../contracts/validate";
import { DEFAULT_SCOPE, MOCK_TENANTS } from "../mock/data";
import { SyntheticLabel } from "./SyntheticLabel";

/** Tenant / brand / property switcher over SYNTHETIC mock data. Brand "none" = agency scope. */
export function ScopeSwitcher() {
  const [scope, setScope] = useState<Scope>(DEFAULT_SCOPE);
  const ids = { t: useId(), b: useId(), p: useId() };
  const tenant = MOCK_TENANTS.find((t) => t.tenant_id === scope.tenant_id) ?? MOCK_TENANTS[0];
  const brand = tenant.brands.find((b) => b.brand_id === scope.brand_id) ?? null;
  const validity = useMemo(() => validateScope(scope), [scope]);

  return (
    <form aria-labelledby="scope-heading" onSubmit={(e) => e.preventDefault()} className="stack">
      <h2 id="scope-heading">
        Scope <SyntheticLabel />
      </h2>
      <div className="scope-form">
      <div className="field">
        <label htmlFor={ids.t}>Tenant</label>
        <select
          className="select"
          id={ids.t}
          value={scope.tenant_id}
          onChange={(e) => setScope({ tenant_id: e.target.value, brand_id: null, property_id: null })}
        >
          {MOCK_TENANTS.map((t) => (
            <option key={t.tenant_id} value={t.tenant_id}>{t.label}</option>
          ))}
        </select>
      </div>
      <div className="field">
        <label htmlFor={ids.b}>Brand</label>
        <select
          className="select"
          id={ids.b}
          value={scope.brand_id ?? ""}
          onChange={(e) => setScope({ ...scope, brand_id: e.target.value || null, property_id: null })}
        >
          <option value="">— none (agency scope) —</option>
          {tenant.brands.map((b) => (
            <option key={b.brand_id} value={b.brand_id}>{b.label}</option>
          ))}
        </select>
      </div>
      <div className="field">
        <label htmlFor={ids.p}>Property</label>
        <select
          className="select"
          id={ids.p}
          value={scope.property_id ?? ""}
          disabled={brand === null}
          onChange={(e) => setScope({ ...scope, property_id: e.target.value || null })}
        >
          <option value="">— none —</option>
          {(brand?.properties ?? []).map((p) => (
            <option key={p.property_id} value={p.property_id}>{p.label}</option>
          ))}
        </select>
      </div>
      </div>
      <p aria-live="polite" data-testid="scope-output" className="scope-out">
        Current scope (snake_case wire): <code>{JSON.stringify(scope)}</code>
        {validity.ok ? " — valid" : ` — invalid: ${validity.errors.join("; ")}`}
      </p>
    </form>
  );
}
