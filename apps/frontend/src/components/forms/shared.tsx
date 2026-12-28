"use client";

/**
 * Shared pieces for the workflow submission forms (W01, W11, W21, W22, W23, W24, W06). A form only submits
 * through the BFF and renders what the backend returned: the execution, its status and the approval it waits
 * on. No form can approve, publish or activate anything; the requester can never decide their own run.
 */
import Link from "next/link";
import { useMemo, type ReactNode } from "react";
import type { ApiMode } from "../../lib/mode";
import type { ContextResponse } from "../../contracts/generated";
import { SandboxApiError, sandboxApi } from "../../lib/sandbox-client";
import { humanize, shortId } from "../../lib/format";
import { useSandbox } from "../../lib/use-sandbox";
import { useClientRead } from "../ClientReadGate";
import { Notice } from "../ui/primitives";
import { ApprovalLink, KindBadge, runKinds } from "../ui/workflow";

export function newKey(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `k-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

export function errText(e: unknown): string {
  if (e instanceof SandboxApiError) return `${e.message} (${e.errorCode})`;
  return e instanceof Error ? e.message : "Unknown error";
}

/** Client-side mirrors of backend patterns (the backend re-validates every field). */
export const PATTERNS = {
  uuid: /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/,
  role: /^A(?:0[1-9]|[1-5][0-9]|6[0-5])$/,
  capability: /^(?:C\d{3}|O\d{2}|V4C\d{2})$/,
  connector: /^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$/,
  vaultRef: /^vault:\/\/sandbox\/[a-z0-9][a-z0-9_-]{0,63}\/[a-z0-9][a-z0-9_-]{0,63}\/[a-z0-9][a-z0-9_-]{0,119}\/[a-z0-9][a-z0-9._-]{0,63}$/,
  promptRef: /^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$/,
  evaluator: /^[a-z0-9][a-z0-9:._-]{2,63}$/,
  utcMinute: /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?Z$/,
  eventRef: /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$/,
  jurisdiction: /^[A-Z]{2}(-[A-Z0-9]{1,3})?$/,
  slug: /^[a-z0-9]+(?:-[a-z0-9]+)*$/,
};

/** Length check helper: returns an error message or null. */
export function lenErr(label: string, v: string, min: number, max: number): string | null {
  const n = v.trim().length;
  if (n < min) return `${label}: at least ${min} characters`;
  if (n > max) return `${label}: at most ${max} characters`;
  return null;
}

/** A number typed by a human; "" stays missing (never coerced to 0). */
export function numOrNull(v: string): number | null {
  if (v.trim() === "") return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

/** Who this console acts as (connected mode only). Used to state honestly that the requester cannot decide. */
export function useActor(mode: ApiMode): string | null {
  const { state } = useSandbox<ContextResponse>(mode, sandboxApi.context);
  return state.data?.actor_id ?? null;
}

export function RequesterNotice({ actorId }: { actorId: string | null }) {
  return (
    <p className="muted" data-testid="requester-notice">
      Submitted as {actorId ? <code>{actorId}</code> : "the signed-in person"}. The system refuses a decision by the requester: a different named
      human decides in Approvals. This console has no approve, publish or activate action.
    </p>
  );
}

export interface SubmittedRun {
  execution_id: string;
  status: string;
  approval_id?: string | null;
  approval_decision?: string | null;
  failure_code?: string | null;
  failure_message?: string | null;
}

/** The run a form just created, exactly as the backend returned it. */
export function SubmissionOutcome({ run, what, actorId, testId, children }: { run: SubmittedRun; what: string; actorId: string | null; testId: string; children?: ReactNode }) {
  const kinds = runKinds(run.status, run.approval_id, run.approval_decision);
  return (
    <div role="status" className="stack" data-testid={testId} data-status={run.status} data-execution-id={run.execution_id}>
      <Notice tone={run.approval_id ? "ok" : "warn"}>
        Run <code title={run.execution_id}>{shortId(run.execution_id)}</code> recorded with status {humanize(run.status)}.{" "}
        {run.approval_id
          ? "It now waits for an independent named human. Nothing was applied or published."
          : `${run.failure_message ? `${run.failure_message}. ` : ""}No approval was created; nothing was applied or published.`}
      </Notice>
      <div className="chip-row">
        {kinds.map((k) => (
          <KindBadge key={k} kind={k} />
        ))}
      </div>
      {children}
      <ApprovalLink approvalId={run.approval_id} decision={run.approval_decision} what={what} />
      {run.approval_id ? <RequesterNotice actorId={actorId} /> : null}
    </div>
  );
}

/** Validation messages shown under a form (the submit button stays disabled while any exist). */
export function FormErrors({ errors, testId }: { errors: string[]; testId: string }) {
  if (errors.length === 0) return null;
  return (
    <ul className="muted" data-testid={testId} style={{ margin: 0, paddingLeft: "1.1rem" }}>
      {errors.map((e, i) => (
        <li key={i}>{e}</li>
      ))}
    </ul>
  );
}

export function BrandSelect({ id, brands, value, onChange }: { id: string; brands: { brand_id: string; name?: string | null }[]; value: string; onChange: (v: string) => void }) {
  if (useClientRead()) return null; // chosen below the title of the page
  // Mission 42: with no brand every brand-scoped list on the page is empty because nothing was asked, not because
  // there is nothing (typically a Super Admin: these pages read the account's own organization only).
  if (brands.length === 0)
    return (
      <div data-testid="no-brand-in-scope">
        <Notice tone="warn">
          <strong>Your account may see no brand yet, so nothing was loaded here.</strong> Empty lists on this page are not results: it reads only the brands of your own organization, which has
          none. <Link href="/workspace">Choose a client and brand in the client workspace</Link>
        </Notice>
      </div>
    );
  if (brands.length === 1)
    // Batch 9 lane 5: say which brand is in scope (the backend lists only brands this principal is authorized for).
    return (
      <p className="small muted" data-testid="brand-scope-single" style={{ margin: 0 }}>
        Brand <strong>{brands[0].name ?? brands[0].brand_id}</strong>.
      </p>
    );
  return (
    <div className="field">
      <label htmlFor={id}>Brand</label>
      <select id={id} className="select" value={value} onChange={(e) => onChange(e.target.value)}>
        {brands.map((b) => (
          <option key={b.brand_id} value={b.brand_id}>
            {b.name ?? b.brand_id}
          </option>
        ))}
      </select>
    </div>
  );
}

/** Final mission FM-6: the principal's roles from GET /sandbox/v1/context (null offline or until loaded). Display
 * only: pass to `roleBlock` (lib/roles.ts) to disable a control with its reason; the backend still authorizes. */
export function useActorRoles(mode: ApiMode): string[] | null {
  const reading = !!useClientRead(); // the backend hands these requests the reading role alone (core/client_read.py)
  const { state } = useSandbox<ContextResponse>(mode, sandboxApi.context);
  return useMemo(() => (reading ? ["platform_client_reader"] : (state.data?.roles ?? null)), [reading, state.data]);
}

/** For somebody limited to one property: why they only read what belongs to the whole brand. */
export const WHOLE_BRAND = "This belongs to the whole brand. You work for one property, so you can read it. Somebody who works for the whole brand changes it.";
/** For somebody limited to one property, on a page with things of several properties. */
export const YOUR_PROPERTY = "You work for one property and change only what belongs to it. Somebody who works for the whole brand changes the rest.";

/** `sentence` when this person is limited to one property, otherwise nothing. Display only: the backend decides (publishing/registries/store.py `theirs`). */
export function usePropertyLimit(mode: ApiMode, sentence: string): string | null {
  const reading = !!useClientRead();
  const { state } = useSandbox<ContextResponse>(mode, sandboxApi.context);
  return !reading && state.data?.limited_to_property ? sentence : null;
}
