/**
 * SYNTHETIC production-run sample for Offline Demo Mode (shapes: generated ProductionRunList / ProductionRunOut).
 * Stage keys/names mirror lane 3's STAGES table (production_b9c.py). Provenance is deterministic or mock only: no stage
 * is AI-generated, nothing is published, and the run waits on an independent approval.
 */
import type { ProductionRunList, ProductionRunOut, StageOut } from "../contracts/generated";

const T = "2026-01-01T00:00:00.000Z";
const RUN = "prod-sample-0001";
const DEFS: [string, string][] = [
  ["research", "Research (W02/W03)"],
  ["opportunity_discovery", "Opportunity discovery"],
  ["topic_selection", "Topic selection"],
  ["content_strategy", "Content strategy"],
  ["agent_delegation", "Agent delegation (registry plan)"],
  ["script_generation", "Script / copy generation"],
  ["brand_memory", "Brand memory retrieval"],
  ["claim_extraction", "Claim extraction"],
  ["evidence_matching", "Evidence matching"],
  ["compliance", "Compliance assistance"],
  ["creative_direction", "Creative direction"],
  ["image_generation", "Image generation"],
  ["voiceover", "Voiceover generation"],
  ["video_composition", "Video composition / media rendering"],
  ["evaluation", "Content evaluation"],
  ["approval", "Independent approval"],
  ["scheduling", "Scheduling preparation (W14)"],
  ["performance", "Performance analysis (W16)"],
  ["optimization", "Optimization proposal (W18)"],
];
const MOCK_KEYS = new Set(["script_generation", "claim_extraction", "evaluation"]);

const stages: StageOut[] = DEFS.map(([key, name], i): StageOut => {
  const index = i + 1;
  const status: StageOut["status"] = index < 16 ? (key === "image_generation" || key === "voiceover" ? "NOT_APPLICABLE" : "PASS") : index === 16 ? "WAITING" : "PENDING";
  return {
    index,
    key,
    name,
    status,
    reason: status === "WAITING" ? "sample: waiting for an independent approver" : status === "NOT_APPLICABLE" ? "sample: not part of this pipeline" : status === "PENDING" ? "" : "sample",
    provenance: { kind: MOCK_KEYS.has(key) ? "mock" : "deterministic" },
    evidence: {},
    artifacts: [],
    media: [],
    started_at: status === "PENDING" ? null : T,
    finished_at: status === "PASS" || status === "NOT_APPLICABLE" ? T : null,
  };
});

export const MOCK_PRODUCTION_RUN: ProductionRunOut = {
  run_id: RUN,
  status: "AWAITING_APPROVAL",
  run_status: "AWAITING_APPROVAL",
  pipeline: "whatsapp",
  workflow_id: "W06",
  brand_id: "brand-synthetic-a",
  property_id: null,
  topic: "Sample topic (synthetic)",
  channel_id: "sample-channel",
  requested_by: "sample-actor",
  waiting_for: { stage: "approval", approval_id: "appr-sample-0001" },
  ai: { requested_mode: "mock", effective_mode: "mock", real_gate_refusals: [] },
  stages,
  invariants: { published: false },
  published: false,
  real_spend_authorized: false,
  version: "sample",
  created_at: T,
  updated_at: T,
  synthetic: true,
};

export const MOCK_PRODUCTION_RUNS: ProductionRunList = {
  items: [{ run_id: RUN, run_status: "AWAITING_APPROVAL", pipeline: "whatsapp", brand_id: "brand-synthetic-a", topic: "Sample topic (synthetic)", counts: { PASS: 13, WAITING: 1, PENDING: 3, NOT_APPLICABLE: 2 }, created_at: T, synthetic: true }],
  synthetic: true,
};
