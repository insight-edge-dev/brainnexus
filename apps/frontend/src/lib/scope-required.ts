/**
 * Mission 42: "no client / no brand selected" as the backend reports it.
 *
 * Mission 43: HTTP 422 with a dedicated code. BRAND_REQUIRED: a tenant-wide principal named no brand. CLIENT_REQUIRED: a
 * platform administrator named no client. The message text is not read. One exception: the research routes still answer
 * the missing brand with the shared code VALIDATION_FAILED, so there (and only there) the start of the message decides.
 */
export type MissingScope = "client" | "brand";

export function missingScope(e: { status: number; error_code: string; message: string } | null | undefined): MissingScope | null {
  if (!e || e.status !== 422) return null;
  if (e.error_code === "BRAND_REQUIRED") return "brand";
  if (e.error_code === "CLIENT_REQUIRED") return "client";
  if (e.error_code === "VALIDATION_FAILED" && /^brand_id is required for a multi-brand principal\b/.test(e.message)) return "brand";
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
