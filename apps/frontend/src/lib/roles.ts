/**
 * Final mission FM-6: role-aware controls. The roles come from GET /sandbox/v1/context (the backend principal of this
 * console). Display only: a control is disabled with its reason when the principal lacks every role the backend
 * requires for that action; the backend still authorizes every request (and decides MFA, scope, self-approval).
 * Unknown roles (offline, or context not loaded) never disable anything by themselves.
 */

import { roleText, rolesText } from "./role-names";

/** Backend role requirements mirrored from the routers (keep in sync; the backend is authoritative). */
export const ROLE_REQUIREMENTS = {
  /** sandbox/usage_router.py WRITE_ROLES: rate cards, FX records, invoice entries, usage lines. */
  usageEvidence: { anyOf: ["publisher", "brand_editor"], what: "Recording usage, rate-card, FX or invoice evidence" },
  /** sandbox/media_router.py WRITE_ROLES. */
  presenterClip: { anyOf: ["publisher", "brand_editor"], what: "Giving up a presenter clip" },
  /** publishing/registries/store.py AUTHOR_ROLES. */
  registryAuthor: { anyOf: ["brand_editor", "publisher"], what: "Recording or revoking a registry entry" },
  /** publishing/registries/store.py REVIEWER_ROLE (human, never the author). */
  registryReviewer: { anyOf: ["sandbox_approver"], what: "Reviewing a registry entry" },
  /** sandbox/platforms_router.py (fm-5): channel config, OAuth start, dispatch, receipts, requeue. */
  platformPublisher: { anyOf: ["publisher"], what: "This change of a channel" },
  /** sandbox/platforms_router.py: work orders, cancel, imports. */
  platformEditor: { anyOf: ["publisher", "brand_editor"], what: "Preparing a delivery by hand or entering figures" },
  /** sandbox/research_router.py WRITE_ROLES. */
  researchEditor: { anyOf: ["publisher", "brand_editor"], what: "Entering figures or observed demand" },
  /** Mission 37 core/clients.py PLATFORM_ADMIN_ROLE (human, operator tenant, tenant-wide). */
  platformAdmin: { anyOf: ["platform_admin"], what: "Managing clients, limits and plans" },
  /** core/clients.py CLIENT_ADMIN_ROLE: client profile and brand changes (platform_admin also allowed). */
  clientAdmin: { anyOf: ["tenant_admin", "platform_admin"], what: "Changing the client profile or its brands" },
  /** core/owner_toggle_service.py: a human administrator of the whole client, or a platform administrator who names the client. */
  ownerToggle: { anyOf: ["tenant_admin", "platform_admin"], what: "Switching something off or asking for it to be on" },
  /** publishing/accounts.py ACCOUNT_ROLES. */
  accountWriter: { anyOf: ["tenant_admin", "publisher", "platform_admin"], what: "Adding or changing a social account" },
  /** workflows/automation/store.py AUTHOR_ROLES. */
  automationAuthor: { anyOf: ["tenant_admin", "brand_editor", "publisher", "platform_admin"], what: "Creating or editing an automation, its schedules or runs" },
  /** workflows/automation/store.py APPROVER_ROLES (human, never the author: SELF_APPROVAL). */
  automationApprover: { anyOf: ["sandbox_approver", "tenant_admin"], what: "Approving an automation version" },
  /** workflows/automation/store.py RUNNER_ROLE (or a human tenant_admin). */
  automationRunner: { anyOf: ["automation_runner", "tenant_admin"], what: "Running one scheduler pass" },
  /** memory/brand_memory.py + intelligence.py: brand_editor adds trusted knowledge and reviews chunks (independent). */
  knowledgeEditor: { anyOf: ["brand_editor"], what: "Adding trusted knowledge or reviewing a knowledge chunk" },
  /** Mission 38 lane E (assumed): client team management is a human tenant_admin action (platform_admin also allowed). */
  teamAdmin: { anyOf: ["tenant_admin", "platform_admin"], what: "Adding, changing or disabling a team member" },
  /** sandbox/credit_router.py RUN_ROLES. */
  creditRun: { anyOf: ["publisher", "brand_editor", "founder"], what: "Comparing, holding and closing credits" },
  /** sandbox/pipeline_router.py WRITE_ROLES. */
  pipelineRun: { anyOf: ["publisher", "brand_editor"], what: "Making the content of a calendar entry" },
  /** sandbox/guardian_router.py, security_router.py and benchmark_router.py WRITE_ROLES, in the platform's own organization. */
  platformStart: { anyOf: ["publisher", "brand_editor"], what: "Starting it" },
  /** sandbox/calendar_router.py WRITE_ROLES. */
  calendarWriter: { anyOf: ["publisher", "brand_editor"], what: "Planning, moving or cancelling an entry" },
  /** memory/learning_center.py PROPOSER_ROLES. */
  learningProposer: { anyOf: ["tenant_admin", "brand_editor", "publisher", "sandbox_approver", "platform_admin"], what: "Creating a learning proposal" },
  /** media/rights_records.py decide (human approver, never the person who registered the asset). */
  mediaRights: { anyOf: ["sandbox_approver"], what: "Deciding media rights" },
} as const;

export type RoleRequirement = { anyOf: readonly string[]; what: string };

/** null = allowed (or unknown); otherwise the reason shown next to the disabled control. */
export function roleBlock(roles: readonly string[] | null | undefined, req: RoleRequirement): string | null {
  if (!roles) return null;
  if (req.anyOf.some((r) => roles.includes(r))) return null;
  const need = [...new Set(req.anyOf.map(roleText))].join(" or ");
  return `${req.what} needs this role: ${need}. You have: ${rolesText(roles)}.`;
}
