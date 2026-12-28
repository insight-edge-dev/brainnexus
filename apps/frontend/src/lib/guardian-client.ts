/**
 * Client for the NEXUS Guardian endpoints (Batch 5 lane E): W27 business continuity (/sandbox/v1/continuity) and
 * W28 asset & provider lifecycle (/sandbox/v1/lifecycle). Types come from the generated contract.
 *
 * A check only submits observations (manual or synthetic); the backend never retries, restores, recharges, switches,
 * probes, renews, grants or publishes, and every run ends pending an independent human in Approvals or HELD. There is
 * deliberately no approve, acknowledge, reset or restore function here.
 */
import type { ContinuityCheckCreate, GuardianRunList, GuardianRunResult, LifecycleCheckCreate } from "../contracts/generated";
import { sandboxGet, sandboxPost } from "./sandbox-client";

export type { GuardianRunList, GuardianRunResult } from "../contracts/generated";

export type GuardianWorkflow = "W27" | "W28";

export const GUARDIAN_PREFIX: Record<GuardianWorkflow, "continuity" | "lifecycle"> = { W27: "continuity", W28: "lifecycle" };

/** Observation arrays each check accepts (contract maxItems), in the order the backend pipeline reads them. */
export const OBSERVATION_FIELDS: Record<GuardianWorkflow, { key: string; max: number }[]> = {
  W27: [
    { key: "provider_events", max: 100 },
    { key: "billing", max: 10 },
    { key: "lanes", max: 30 },
    { key: "security_incidents", max: 20 },
  ],
  W28: [
    { key: "assets", max: 100 },
    { key: "endpoints", max: 100 },
    { key: "credentials", max: 50 },
    { key: "capacity", max: 100 },
  ],
};

export const guardianApi = {
  runs: (wf: GuardianWorkflow, brandId: string) =>
    sandboxGet<GuardianRunList>(`${GUARDIAN_PREFIX[wf]}/runs?brand_id=${encodeURIComponent(brandId)}&limit=50`),
  check: (wf: GuardianWorkflow, body: ContinuityCheckCreate | LifecycleCheckCreate, key: string) =>
    sandboxPost<GuardianRunResult>(`${GUARDIAN_PREFIX[wf]}/checks`, body, key),
};

/**
 * Parses the optional observations JSON a human typed. "" means no observations. The result must be an object
 * whose only keys are this workflow's observation arrays (each an array of objects within the contract limit).
 * Returns the parsed object or the list of problems; the backend re-validates everything.
 */
export function parseObservations(wf: GuardianWorkflow, raw: string): { ok: true; value: Record<string, Record<string, unknown>[]> } | { ok: false; errors: string[] } {
  if (raw.trim() === "") return { ok: true, value: {} };
  let v: unknown;
  try {
    v = JSON.parse(raw);
  } catch {
    return { ok: false, errors: ["Observations: not readable"] };
  }
  if (v === null || typeof v !== "object" || Array.isArray(v)) return { ok: false, errors: ["Observations: not in the expected form"] };
  const fields = OBSERVATION_FIELDS[wf];
  const errors: string[] = [];
  const out: Record<string, Record<string, unknown>[]> = {};
  for (const [k, arr] of Object.entries(v as Record<string, unknown>)) {
    const f = fields.find((x) => x.key === k);
    if (!f) {
      errors.push(`Observations: unknown key "${k}" (allowed: ${fields.map((x) => x.key).join(", ")})`);
      continue;
    }
    if (!Array.isArray(arr) || !arr.every((x) => x !== null && typeof x === "object" && !Array.isArray(x))) {
      errors.push(`Observations: "${k}" must be an array of objects`);
      continue;
    }
    if (arr.length > f.max) {
      errors.push(`Observations: "${k}" allows at most ${f.max} items`);
      continue;
    }
    out[k] = arr as Record<string, unknown>[];
  }
  return errors.length ? { ok: false, errors } : { ok: true, value: out };
}
