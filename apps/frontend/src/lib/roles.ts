/**
 * Final mission FM-6: role-aware controls. The roles come from GET /sandbox/v1/context (the backend principal of this
 * console). Display only: a control is disabled with its reason when the principal lacks every role the backend
 * requires for that action; the backend still authorizes every request (and decides MFA, scope, self-approval).
 * Unknown roles (offline, or context not loaded) never disable anything by themselves.
 */

/** Backend role requirements mirrored from the routers (keep in sync; the backend is authoritative). */
export const ROLE_REQUIREMENTS = {
  /** sandbox/usage_router.py WRITE_ROLES: rate cards, FX records, invoice entries, usage lines. */
  usageEvidence: { anyOf: ["publisher", "brand_editor"], what: "Recording usage, rate-card, FX or invoice evidence" },
  /** publishing/registries/store.py AUTHOR_ROLES. */
  registryAuthor: { anyOf: ["brand_editor", "publisher"], what: "Recording or revoking a registry entry" },
  /** publishing/registries/store.py REVIEWER_ROLE (human, never the author). */
  registryReviewer: { anyOf: ["sandbox_approver"], what: "Reviewing a registry entry" },
  /** sandbox/platforms_router.py (fm-5): channel config, OAuth start, dispatch, receipts, requeue. */
  platformPublisher: { anyOf: ["publisher"], what: "This platform action (config, OAuth, dispatch, receipt, requeue)" },
  /** sandbox/platforms_router.py: work orders, cancel, imports. */
  platformEditor: { anyOf: ["publisher", "brand_editor"], what: "Creating or cancelling a work order or recording an import" },
} as const;

export type RoleRequirement = { anyOf: readonly string[]; what: string };

/** null = allowed (or unknown); otherwise the reason shown next to the disabled control. */
export function roleBlock(roles: readonly string[] | null | undefined, req: RoleRequirement): string | null {
  if (!roles) return null;
  if (req.anyOf.some((r) => roles.includes(r))) return null;
  const have = roles.length ? roles.join(", ") : "none";
  return `${req.what} needs the ${req.anyOf.join(" or ")} role; this principal has: ${have}. The backend refuses it (403 FORBIDDEN).`;
}
