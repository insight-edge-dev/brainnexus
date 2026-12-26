"use client";

/**
 * The brand form as one request (Mission 45, T16): the answers are checked, one person decides under Approvals, and the
 * approved answers become a draft property with its region, goals, rights note and proposed address. Nothing is activated.
 */
import Link from "next/link";
import { useCallback, useId } from "react";
import type { LaunchProperty, OnboardingCreate, OnboardingResult } from "../../contracts/generated";
import { REGIONS, codeName } from "../../lib/launch-client";
import { formatUtc } from "../../lib/format";
import { useKept } from "../../lib/kept";
import type { ApiMode } from "../../lib/mode";
import { intentKey } from "../../lib/multiclient-client";
import { sandboxApi } from "../../lib/sandbox-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError, ActionStatus, useAction, type WorkspaceScope } from "../m37/common";
import { EmptyState, LoadingState, StatusBadge } from "../ui/primitives";
import { Field, SaveRow, useErrors } from "./fields";

const EMPTY = { fresh: false, name: "", niche: "", description: "", metric: "", target: "", unit: "", days: "90", region: "", address: "" };

export function BrandFormCheck({ mode, scope, properties, onOpen }: { mode: ApiMode; scope: WorkspaceScope; properties: LaunchProperty[]; onOpen: (propertyId: string) => void }) {
  const id = useId();
  const brand = scope.brandId as string;
  const load = useCallback(() => sandboxApi.onboardingRuns(brand), [brand]);
  const runs = useSandbox(mode, load);
  const a = useAction();
  const [v, setV] = useKept(`${scope.actorId ?? ""}:${brand}:form`, EMPTY);
  const { fresh } = v;
  const set = (k: Exclude<keyof typeof EMPTY, "fresh">) => (e: { target: { value: string } }) => setV({ ...v, [k]: e.target.value });
  const target = Number(v.target);
  const days = Number(v.days);
  const { shown, wrong, submit } = useErrors({
    name: fresh && v.name.trim().length < 2 ? "Give the new brand a name." : null,
    niche: v.niche.trim().length < 3 ? "Say in a few words what the subject is." : null,
    description: v.description.trim().length < 3 ? "Say in one or two sentences what the brand is about." : null,
    metric: v.metric.trim().length < 3 ? "Say what is counted, for example: approved posts." : null,
    target: v.target.trim() === "" || !Number.isFinite(target) || target < 0 ? "Write a number, 0 or more." : null,
    unit: v.unit.trim() ? null : "Write the unit, for example: posts.",
    days: !Number.isInteger(days) || days < 7 || days > 365 ? "A whole number from 7 to 365." : null,
    address: v.address.trim() && !/^https:\/\/[^\s/@]+\.[^\s@]+$/.test(v.address.trim()) ? "This is not a full address. Write it like https://example.com" : null,
  });
  const send = () =>
    void a
      .run(async () => {
        const body: OnboardingCreate = {
          brand_id: brand, mode: fresh ? "new_brand_proposal" : "existing_brand", proposed_brand_name: fresh ? v.name.trim() : null, niche: v.niche.trim(), description: v.description.trim(),
          objectives: [{ metric: v.metric.trim(), target, unit: v.unit.trim(), horizon_days: days, baseline: null }], jurisdiction: v.region || null, commercial_destination: v.address.trim() || null, credential_refs: [],
        };
        const r = await sandboxApi.createOnboardingRun(body, intentKey("brand-form"));
        return r.approval_id ? "Checked. Another person now decides about it under Approvals." : `Not passed on: ${r.failure_message ?? "the check found open points, see below"}.`;
      })
      .then((ok) => {
        runs.refresh();
        if (ok) setV(EMPTY);
      });
  const items = runs.state.data?.items ?? null;
  return (
    <div className="stack" data-testid="brand-form-check">
      <form className="stack" noValidate onSubmit={(e) => submit(e, send)}>
        <div className="form-grid">
          <div className="field">
            <label htmlFor={`${id}-m`}>For</label>
            <select id={`${id}-m`} className="select" data-testid="bf-mode" value={fresh ? "new" : "old"} onChange={(e) => setV({ ...v, fresh: e.target.value === "new" })}>
              <option value="old">{scope.brands.find((b) => b.brand_id === brand)?.name ?? brand}</option>
              <option value="new">A new brand</option>
            </select>
          </div>
          {fresh ? <Field id={`${id}-n`} label="Name of the new brand" error={shown.name}><input id={`${id}-n`} className="input" data-testid="bf-name" value={v.name} maxLength={120} onChange={set("name")} /></Field> : null}
          <Field id={`${id}-s`} label="Subject" error={shown.niche}><input id={`${id}-s`} className="input" data-testid="bf-niche" value={v.niche} maxLength={160} onChange={set("niche")} /></Field>
          <Field id={`${id}-d`} label="What it is about" error={shown.description}><textarea id={`${id}-d`} className="textarea" data-testid="bf-description" value={v.description} maxLength={1000} onChange={set("description")} /></Field>
          <Field id={`${id}-g`} label="Goal: what counts" error={shown.metric}><input id={`${id}-g`} className="input" data-testid="bf-metric" value={v.metric} maxLength={120} placeholder="for example: approved posts" onChange={set("metric")} /></Field>
          <Field id={`${id}-t`} label="How many" error={shown.target}><input id={`${id}-t`} className="input" data-testid="bf-target" inputMode="decimal" value={v.target} onChange={set("target")} /></Field>
          <Field id={`${id}-u`} label="Unit" error={shown.unit}><input id={`${id}-u`} className="input" data-testid="bf-unit" value={v.unit} maxLength={32} placeholder="posts" onChange={set("unit")} /></Field>
          <Field id={`${id}-h`} label="Within how many days" error={shown.days}><input id={`${id}-h`} className="input" data-testid="bf-days" inputMode="numeric" value={v.days} onChange={set("days")} /></Field>
          <Field id={`${id}-r`} label="Region (optional)"><select id={`${id}-r`} className="select" value={v.region} onChange={set("region")}><option value="">Not decided</option>{REGIONS.filter((x) => x !== "worldwide").map((x) => <option key={x} value={x}>{codeName("region", x)}</option>)}</select></Field>
          <Field id={`${id}-a`} label="Website or shop (optional)" error={shown.address} hint="It is proposed; another person approves it."><input id={`${id}-a`} className="input" data-testid="bf-address" value={v.address} maxLength={200} placeholder="https://" onChange={set("address")} /></Field>
        </div>
        <SaveRow can busy={a.busy} wrong={wrong} label="Check and pass on" testId="bf-send" />
        <ActionStatus a={a} testId="bf" />
      </form>
      <h3>Earlier forms of this brand</h3>
      {runs.state.status === "error" && !items ? <ActionError error={runs.state.error} testId="bf-error" /> : !items ? <LoadingState label="Loading the forms…" rows={2} /> : items.length === 0 ? <EmptyState title="No form yet" testId="bf-empty" /> : (
        <ul className="list">{items.map((r) => <Earlier key={r.execution_id} r={r} made={properties.find((p) => p.from_form === r.execution_id) ?? null} onOpen={onOpen} />)}</ul>
      )}
    </div>
  );
}

function Earlier({ r, made, onOpen }: { r: OnboardingResult; made: LaunchProperty | null; onOpen: (id: string) => void }) {
  const [tone, label] = made ? ["ok", "Approved"] : r.approval_decision === "REJECTED" ? ["failed", "Refused"] : r.approval_decision === "GO" ? ["hold", "Approved, no property made"] : r.approval_id ? ["pending", "Waits for a decision"] : ["hold", "Stopped by the check"];
  const open = (r.checklist ?? []).filter((c) => c.status !== "PASS");
  return (
    <li className="list-row" data-testid="bf-run" data-made={made ? "yes" : "no"}>
      <span>
        <strong>{r.proposed_brand_name ?? r.niche ?? "Brand form"}</strong> <StatusBadge value={tone} label={label} />
        {r.created_at ? <span className="small muted"> {formatUtc(r.created_at)}</span> : null}
        {!made && r.approval_decision === "GO" ? <span className="small muted" style={{ display: "block" }}>The brand limit of the plan may be reached. The answers are kept; add the brand or property above.</span> : null}
        {!r.approval_id && r.failure_message ? <span className="small muted" style={{ display: "block" }}>{r.failure_message}</span> : null}
        {!made && open.length ? <details className="small"><summary>{open.length === 1 ? "One open point" : `${open.length} open points`}</summary><ul>{open.map((c) => <li key={c.check_id}>{c.label}: {c.detail}</li>)}</ul></details> : null}
      </span>
      {made ? <button type="button" className="btn btn-sm" data-testid="bf-open" onClick={() => onOpen(made.property_id)}>Open {made.name}</button> : r.approval_id && r.approval_decision !== "REJECTED" && r.approval_decision !== "GO" ? <Link className="btn btn-sm" href="/approvals">To the approvals</Link> : null}
    </li>
  );
}
