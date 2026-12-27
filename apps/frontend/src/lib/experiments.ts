/** Mission 45: planned comparisons of two versions (learning/experiments). The groups and results come from the server only. */
import type { Experiment, ExperimentIn, ExperimentList } from "../contracts/generated";
import { humanize } from "./format";
import type { Tone } from "./intelligence-use";
import { sandboxGet, sandboxPost } from "./sandbox-client";

const seg = encodeURIComponent;
interface Of {
  tenant_id: string;
  brand_id: string;
}
const act = (what: string) => (id: string, of: Of, note: string, key: string) => sandboxPost<Experiment>(`learning/experiments/${seg(id)}/${what}`, { ...of, note }, key);

export const experimentsApi = {
  list: (of: Of) => sandboxGet<ExperimentList>(`learning/experiments?${new URLSearchParams({ ...of })}`),
  plan: (body: ExperimentIn, key: string) => sandboxPost<Experiment>("learning/experiments", body, key),
  join: (id: string, of: Of, jobId: string, key: string) => sandboxPost<Experiment>(`learning/experiments/${seg(id)}/pieces`, { ...of, job_id: jobId }, key),
  approve: act("approve"),
  stop: act("stop"),
  promote: act("promote"),
};

export const EXPERIMENT_STATE: Record<Experiment["state"], { text: string; tone: Tone }> = {
  waiting_for_approval: { text: "Waits for a second person", tone: "warn" },
  collecting: { text: "Running", tone: "ok" },
  no_difference: { text: "Finished: no difference", tone: "idle" },
  difference: { text: "Finished: a difference", tone: "ok" },
  stopped: { text: "Stopped", tone: "idle" },
  put_forward: { text: "Proposal made", tone: "ok" },
};

export interface PlanForm {
  account_id: string;
  format: string;
  question: string;
  variable: string;
  version_a: string;
  version_b: string;
  metric: string;
  window_days: string;
  pieces_per_version: string;
}

export function planErrors(f: PlanForm, fewest: number): string[] {
  const out: string[] = [];
  if (!f.account_id) out.push("Choose the account.");
  if (f.question.trim().length < 10) out.push("Question: at least 10 characters.");
  if (f.version_a.trim().length < 5 || f.version_b.trim().length < 5) out.push("Describe both versions, at least 5 characters each.");
  else if (f.version_a.trim().toLowerCase() === f.version_b.trim().toLowerCase()) out.push("Both versions say the same.");
  const days = Number(f.window_days);
  if (!Number.isInteger(days) || days < 1 || days > 28) out.push("Days counted: 1 to 28.");
  const n = Number(f.pieces_per_version);
  if (!Number.isInteger(n) || n < fewest || n > 200) out.push(`Pieces per version: ${fewest} to 200.`);
  return out;
}

export const formatText = (f: string): string => ({ youtube_short: "Short video", youtube_longform: "Long video" })[f] ?? humanize(f);
