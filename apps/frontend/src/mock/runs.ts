/**
 * SYNTHETIC samples for /runs in Offline Demo Mode (shapes: generated BrainExecutionList and B6FRunList). Neutral
 * placeholder ids; the plan is illustrative of the recorded JSON shape, not a real registry plan, run or approval.
 */
import type { B6FRunList, BrainExecutionList } from "../contracts/generated";

const BRAND = "brand-synthetic-a";

export const MOCK_BRAIN_EXECUTIONS: BrainExecutionList = {
  items: [
    {
      execution_id: "exec-synthetic-1",
      status: "HELD",
      brand_id: BRAND,
      property_id: null,
      correlation_id: "corr-synthetic-1",
      temporal_workflow_id: "brain-exec-synthetic-1",
      spec_workflow_id: "W06",
      objective: { objective: "Sample objective (synthetic)", platform: "whatsapp", synthetic: true },
      intent: null,
      sanitization_notes: [],
      context: null,
      plan: {
        workflow_id: "W06",
        workflow_name: "Sample workflow (synthetic)",
        steps: [
          { step_id: "s1", role_id: "sample-role-a", capability_id: "sample-cap-a", action: "Draft (sample)", disposition: "EXECUTE", gate: "none" },
          { step_id: "s2", role_id: "sample-role-b", capability_id: "sample-cap-b", action: "Review (sample)", disposition: "EXECUTE", gate: "human_approval" },
          { step_id: "s3", role_id: "sample-role-c", capability_id: null, action: "Publish (sample)", disposition: "BLOCKED_BY_POLICY", gate: "live_publishing_off" },
        ],
        approval: { level: "sandbox_review", approver_role: "sandbox_approver", reasons: ["sample reason (synthetic)"] },
      },
      steps: [
        { step_id: "s1", role_id: "sample-role-a", capability_id: "sample-cap-a", status: "COMPLETED", attempt: 1, warnings: [] },
        { step_id: "s2", role_id: "sample-role-b", capability_id: "sample-cap-b", status: "HELD", attempt: 1, warnings: ["sample warning (synthetic)"] },
      ],
      result: { holds: ["sample hold: awaiting an independent human (synthetic)"], gates_pending: ["sample gate (synthetic)"] },
      failure: null,
      approval_id: null,
      events: [],
      created_at: "2026-01-01T00:00:00.000Z",
      updated_at: "2026-01-01T00:00:00.000Z",
      synthetic: true,
    },
  ],
  next_cursor: null,
  synthetic: true,
};

export const MOCK_EVIDENCE_RUNS: B6FRunList = {
  items: [
    {
      execution_id: "exec-synthetic-2",
      status: "HELD",
      spec_workflow_id: "W34",
      workflow: "W34",
      approval_id: null,
      approval_decision: null,
      failure_code: null,
      failure_message: null,
      evidence_status: "HELD",
      approval_level: null,
      payload: "Sample summary line (synthetic)",
      steps: [
        { step: 1, capability_id: "sample-cap-a", status: "COMPLETED", findings: ["sample finding (synthetic)"], holds: [] },
        { step: 2, capability_id: "sample-cap-b", status: "HELD", findings: [], holds: ["sample hold: inputs PENDING_OWNER (synthetic)"] },
      ],
      holds: ["sample hold: inputs PENDING_OWNER (synthetic)"],
      gates_pending: ["sample gate (synthetic)"],
      created_at: "2026-01-01T00:00:00.000Z",
      acceptance_evidence: false,
      applied: false,
      published: false,
      synthetic: true,
    },
  ],
  next_cursor: null,
  synthetic: true,
};
