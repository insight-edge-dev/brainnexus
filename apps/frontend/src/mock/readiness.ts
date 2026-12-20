/**
 * SYNTHETIC Central Brain registry and execution samples for Offline Demo Mode (shapes: generated
 * BrainRegistryResponse / BrainExecutionList). Role and capability ids are registry ids already used by the other
 * offline samples; their statuses and the counts below are illustrative placeholders, NOT the real registry state
 * (connect the sandbox backend for that). Nothing here is evidence.
 */
import type { BrainExecutionList, BrainRegistryResponse } from "../contracts/generated";

export const MOCK_BRAIN_REGISTRY: BrainRegistryResponse = {
  registry_sha256: "0".repeat(64),
  source: { kind: "offline_sample", synthetic: true },
  counts: { defined: 4, registered: 4, implemented: 3, tested: 2, executable: 2, capabilities: 8, workflows: 2, role_mappings: 8, implemented_capabilities: 4, executable_capabilities: 3 },
  agents: [
    { role_id: "A14", name: "Chief Editorial Agent", department: "sample", status: "EXECUTABLE", spec_execution_status: null, allowed_tools: ["prompt_registry"], owned_capabilities: ["C018", "C022"], implemented_capabilities: ["C018", "C022"], executable_capabilities: ["C018", "C022"] },
    { role_id: "A41", name: "Chief Compliance Agent", department: "sample", status: "EXECUTABLE", spec_execution_status: null, allowed_tools: [], owned_capabilities: ["C042", "C045"], implemented_capabilities: ["C042"], executable_capabilities: ["C042"] },
    { role_id: "A10", name: "Growth Strategist", department: "sample", status: "IMPLEMENTED", spec_execution_status: null, allowed_tools: [], owned_capabilities: ["C035", "O03"], implemented_capabilities: ["C035"], executable_capabilities: [] },
    { role_id: "A08", name: "Audience Intelligence Agent", department: "sample", status: "REGISTERED", spec_execution_status: null, allowed_tools: [], owned_capabilities: ["O04", "O55"], implemented_capabilities: [], executable_capabilities: [] },
  ],
  routing: "deterministic_rules_v1",
  llm_reasoning: false,
  synthetic: true,
};

const AT = "2026-12-18T09:00:00.000Z";

export const MOCK_BRAIN_EXECUTIONS: BrainExecutionList = {
  items: [
    {
      execution_id: "00000000-0000-4000-8000-0000000b0001",
      brand_id: "brand-synthetic-a",
      property_id: null,
      correlation_id: "corr-sample-1",
      temporal_workflow_id: "central-brain-sample-1",
      spec_workflow_id: "W07",
      status: "AWAITING_APPROVAL",
      approval_id: "00000000-0000-4000-8000-0000000a0001",
      objective: { synthetic: true },
      intent: null,
      plan: null,
      context: null,
      result: null,
      failure: null,
      events: [],
      steps: [],
      sanitization_notes: [],
      created_at: AT,
      updated_at: AT,
      synthetic: true,
    },
    {
      execution_id: "00000000-0000-4000-8000-0000000b0002",
      brand_id: "brand-synthetic-a",
      property_id: null,
      correlation_id: "corr-sample-2",
      temporal_workflow_id: "central-brain-sample-2",
      spec_workflow_id: "W28",
      status: "HELD",
      approval_id: null,
      objective: { synthetic: true },
      intent: null,
      plan: null,
      context: null,
      result: null,
      failure: { failure_class: "POLICY_HOLD", code: "NO_OBSERVATIONS", message: "no asset, endpoint, credential or capacity observation: nothing to evidence" },
      events: [],
      steps: [],
      sanitization_notes: [],
      created_at: AT,
      updated_at: AT,
      synthetic: true,
    },
  ],
  next_cursor: null,
  synthetic: true,
};
