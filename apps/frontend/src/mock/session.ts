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

/** SYNTHETIC lane E auth status sample: no identity provider configured (owner decision pending). */
export const MOCK_AUTH_STATUS: import("../contracts/generated").AuthStatus & { synthetic: true } = {
  oidc: "PENDING",
  reason: "IDP_DECISION_PENDING",
  login_available: false,
  rp_logout_available: false,
  session_cookie: "__Host-bn_session",
  dev_tokens_allowed: true,
  synthetic: true,
};
