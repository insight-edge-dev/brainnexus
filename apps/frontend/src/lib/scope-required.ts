/**
 * Mission 42: "no client / no brand selected" as the backend reports it.
 *
 * The backend has no dedicated error code for this: every brand-scoped route answers a tenant-wide principal without a
 * brand with HTTP 422 VALIDATION_FAILED "brand_id is required for a multi-brand principal", and the tenant-addressed
 * routes answer a platform administrator without a client with "tenant_id is required for a platform administrator".
 * VALIDATION_FAILED is shared with every other rejected body, so status, code and the start of the message are all
 * required. Anything else stays an ordinary rejected request. A dedicated backend code would replace the message test.
 */
export type MissingScope = "client" | "brand";

export function missingScope(e: { status: number; error_code: string; message: string } | null | undefined): MissingScope | null {
  if (!e || e.status !== 422 || e.error_code !== "VALIDATION_FAILED") return null;
  if (/^brand_id is required for a multi-brand principal\b/.test(e.message)) return "brand";
  if (/^tenant_id is required for a platform administrator\b/.test(e.message)) return "client";
  return null;
}

/** Client workspace tabs that hold the same work for a selected client (they address the client by name). */
const WORKSPACE_TAB: [prefix: string, tab: string][] = [
  ["/media", "media"],
  ["/platforms", "connections"],
  ["/cockpit", "analytics"],
  ["/analytics", "analytics"],
  ["/publishing", "publishing"],
  ["/usage", "billing"],
];

export function workspaceHref(pathname: string | null | undefined): string {
  const hit = WORKSPACE_TAB.find(([p]) => pathname === p || pathname?.startsWith(`${p}/`));
  return hit ? `/workspace?tab=${hit[1]}` : "/workspace";
}
