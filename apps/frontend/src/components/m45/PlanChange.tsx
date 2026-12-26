"use client";

/**
 * The plan of a client and the limits that come with it (Mission 45). Choosing a plan only shows the old and the new limits
 * (GET …/plan-preview); nothing changes before they are confirmed with a reason, and the confirmed numbers go back with the
 * request (POST …/plan), so a plan that changed in between is refused instead of taken over unseen.
 */
import { useCallback, useId, useState } from "react";
import type { ClientOut, PlanChangePreview, PlanList } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { platformApi } from "../../lib/multiclient-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError, ActionStatus, ReasonDialog, RoleNote, useAction } from "../m37/common";

const LIMIT_TEXT: Record<PlanChangePreview["limits"][number]["limit"], string> = {
  max_brands: "Brands",
  max_accounts: "Accounts",
  max_automations: "Automations",
  max_concurrent_runs: "Runs at the same time",
};

function LimitsTable({ p, testId }: { p: PlanChangePreview; testId: string }) {
  return (
    <>
      <div className="table-wrap">
        <table data-testid={testId} className="compact">
          <thead>
            <tr>
              {["Limit", "Now", "New", "In use"].map((x) => (
                <th key={x} scope="col">{x}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {p.limits.map((l) => (
              <tr key={l.limit} data-limit={l.limit} data-changed={l.old !== l.new ? "yes" : "no"}>
                <th scope="row">{LIMIT_TEXT[l.limit]}</th>
                <td>{l.old}</td>
                <td>{l.old === l.new ? <span className="muted">{l.new} (same)</span> : <strong>{l.new}</strong>}</td>
                <td>{l.in_use ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {p.limits.some((l) => l.too_low) ? (
        <p className="small" data-testid={`${testId}-too-low`}>
          <strong>The client already has more than the new limit</strong> for: {p.limits.filter((l) => l.too_low).map((l) => LIMIT_TEXT[l.limit].toLowerCase()).join(", ")}.
          What exists stays and keeps working; nothing new can be added until the number is below the limit.
        </p>
      ) : null}
    </>
  );
}

export function PlanChange({ mode, c, block, onSaved }: { mode: ApiMode; c: ClientOut; block: string | null; onSaved: (r: ClientOut) => void }) {
  const id = useId();
  const plans = useSandbox<PlanList>(mode, platformApi.plans);
  const [pick, setPick] = useState<string | null>(null); // null: nothing chosen; "": no plan
  const [asking, setAsking] = useState(false);
  const a = useAction();
  const load = useCallback(() => (pick === null ? Promise.resolve(null) : platformApi.planPreview(c.tenant_id, pick || null)), [pick, c.tenant_id]);
  const preview = useSandbox<PlanChangePreview | null>(mode, load);
  const p = pick !== null && preview.state.status === "ok" ? preview.state.data : null;
  const all = plans.state.data?.items ?? [];
  const now = all.find((x) => x.plan_id === c.plan_id);
  const name = pick === "" ? "No plan" : (p?.new_plan_name ?? pick);
  const same = !!p && p.old_plan_id === p.new_plan_id && p.changes === 0;
  const archived = c.status === "archived";
  return (
    <section className="card mt-2" data-testid="plan-change" aria-labelledby={`${id}-h`}>
      <div className="card-head">
        <div>
          <h2 id={`${id}-h`}>Plan</h2>
          <p>
            Now: <strong data-testid="plan-now">{c.plan_id ? (now?.name ?? c.plan_id) : "no plan"}</strong>. A plan sets the limits below. It has no price yet and starts no payment.
          </p>
        </div>
      </div>
      <div className="card-body stack">
        <div className="field" style={{ maxWidth: 420 }}>
          <label htmlFor={`${id}-p`}>Change to</label>
          <select
            id={`${id}-p`}
            className="select"
            data-testid="plan-pick"
            value={pick ?? "?"}
            disabled={archived || !!block || a.busy || plans.state.status !== "ok"}
            onChange={(e) => {
              setPick(e.target.value === "?" ? null : e.target.value);
              a.reset();
            }}
          >
            <option value="?">Choose a plan to see its limits</option>
            {all.filter((x) => x.active).map((x) => (
              <option key={x.plan_id} value={x.plan_id}>
                {x.name}{x.plan_id === c.plan_id ? " (the plan now)" : ""}
              </option>
            ))}
            {c.plan_id ? <option value="">No plan (the limits stay as they are)</option> : null}
          </select>
          {plans.state.status === "error" ? <span className="field-hint">The plans could not be loaded: {plans.state.error?.message}</span> : null}
          {plans.state.status === "ok" && !all.some((x) => x.active) ? <span className="field-hint">There is no active plan yet. Add one under Plans.</span> : null}
        </div>
        <RoleNote reason={archived ? "An archived client cannot be changed." : block} testId="plan-block" />
        {pick !== null && preview.state.status === "loading" ? <p className="small muted" role="status">Reading the limits…</p> : null}
        {pick !== null && preview.state.status === "error" ? <ActionError error={preview.state.error} testId="plan-preview-error" /> : null}
        {p ? (
          <>
            <LimitsTable p={p} testId="plan-preview" />
            {same ? (
              <p className="small muted" data-testid="plan-same">The client has this plan and exactly these limits already.</p>
            ) : (
              <div>
                <button type="button" className="btn btn-primary" data-testid="plan-continue" disabled={!!block || a.busy} onClick={() => setAsking(true)}>
                  Change the plan…
                </button>
              </div>
            )}
          </>
        ) : null}
        <ActionStatus a={a} testId="plan" />
      </div>
      {asking && p ? (
        <ReasonDialog
          title={`Change the plan to ${name}?`}
          confirmLabel={p.changes ? "Change plan and limits" : "Change plan"}
          busy={a.busy}
          testId="plan-dialog"
          onCancel={() => setAsking(false)}
          onConfirm={(reason) => {
            let saved: ClientOut | null = null;
            void a
              .run(async () => {
                saved = await platformApi.changePlan(c.tenant_id, {
                  plan_id: p.new_plan_id,
                  confirmed_limits: Object.fromEntries(p.limits.map((l) => [l.limit, l.new])),
                  expected_client_version: p.client_version,
                  expected_limits_version: p.limits_version,
                  reason,
                });
                return p.changes ? `The plan is now ${name}, with the new limits.` : `The plan is now ${name}. The limits stay as they are.`;
              })
              .then(() => {
                setAsking(false);
                if (saved) {
                  setPick(null);
                  onSaved(saved);
                } else preview.refresh(); // what was shown may be out of date: show it as it is now
              });
          }}
        >
          <p>{p.changes ? "These limits apply from this moment. Limits set by hand are replaced by the ones of the plan." : "The limits do not change."}</p>
          <LimitsTable p={p} testId="plan-dialog-limits" />
        </ReasonDialog>
      ) : null}
    </section>
  );
}
