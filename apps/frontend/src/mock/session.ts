/**
 * SYNTHETIC principal for Offline Demo Mode (shape: generated ContextResponse, GET /sandbox/v1/context). The actor and
 * scope ids are neutral placeholders that match the other offline samples. Not a real identity, session or token.
 */
import type { ContextResponse } from "../contracts/generated";

export const MOCK_CONTEXT: ContextResponse = {
  actor_id: "sample-operator",
  roles: ["brand_editor"],
  scopes: [{ tenant_id: "tenant-synthetic-1", brand_id: "brand-synthetic-a", property_id: null }],
  synthetic: true,
};
