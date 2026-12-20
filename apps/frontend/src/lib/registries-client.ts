/**
 * Final mission FM-6: consent, destination-verification and platform link-rule registries (Batch 7 lane E backend,
 * publishing/registries). Append-only: RECORD or REVOKE by a human brand_editor/publisher; a RECORD counts (W15) only
 * when ACTIVE, i.e. approved by a different human sandbox_approver (SELF_REVIEW refused). Nothing is published.
 * Client validation mirrors publishing/registries/store.py `validate`; the backend re-validates everything.
 */
import type { RegistryEntryCreate, RegistryEntryList, RegistryEntryView, RegistryReviewCreate } from "../contracts/generated";
import { sandboxGet, sandboxPost } from "./sandbox-client";

export type RegistryName = RegistryEntryView["registry"];
export const REGISTRIES: { id: RegistryName; title: string; subject: string; hint: string }[] = [
  { id: "consent", title: "Consent", subject: "Subject key (e.g. audience or contact list reference)", hint: "Needs a lawful basis and a purpose (3-200 characters each)." },
  { id: "destination", title: "Destination verification", subject: "Destination URL (https, no credentials)", hint: "Marks whether the destination is regulated." },
  { id: "link_rule", title: "Platform link rule", subject: "Platform id (lowercase, e.g. whatsapp)", hint: "Records whether links are allowed on that platform." },
];

const seg = (s: string) => encodeURIComponent(s);

export const registriesApi = {
  entries: (registry: RegistryName, brandId: string) =>
    sandboxGet<RegistryEntryList>(`registries/${registry}/entries?${new URLSearchParams({ brand_id: brandId, limit: "100" })}`),
  create: (registry: RegistryName, body: RegistryEntryCreate, key: string) => sandboxPost<RegistryEntryView>(`registries/${registry}/entries`, body, key),
  review: (registry: RegistryName, entryId: string, body: RegistryReviewCreate, key: string) =>
    sandboxPost<RegistryEntryView>(`registries/${registry}/entries/${seg(entryId)}/review`, body, key),
};

export interface RegistryDraft {
  registry: RegistryName;
  action: "RECORD" | "REVOKE";
  subject: string;
  basis: string;
  purpose: string;
  regulated: boolean;
  linksAllowed: boolean;
  note: string;
}

const PLATFORM = /^[a-z][a-z0-9_]{0,39}$/; // store.py PLATFORM_RE

export function registryDraftErrors(d: RegistryDraft): string[] {
  const e: string[] = [];
  const s = d.subject.trim();
  if (!s) e.push("Subject key is required.");
  if (s.length > 500) e.push("Subject key: at most 500 characters.");
  if (d.registry === "destination" && s) {
    let ok = false;
    try {
      const u = new URL(s);
      ok = u.protocol === "https:" && !!u.hostname && !u.username && !u.password;
    } catch {
      ok = false;
    }
    if (!ok) e.push("A destination subject is an https URL without credentials.");
  }
  if (d.registry === "link_rule" && s && !PLATFORM.test(s)) e.push("A link-rule subject is a platform id (lowercase).");
  if (d.action === "RECORD" && d.registry === "consent") {
    for (const [k, v] of [["Basis", d.basis], ["Purpose", d.purpose]] as const) {
      const n = v.trim().length;
      if (n < 3 || n > 200) e.push(`${k}: 3-200 characters.`);
    }
  }
  const n = d.note.trim().length;
  if (n > 0 && (n < 3 || n > 1000)) e.push("Note: 3-1000 characters (or leave it empty).");
  return e;
}

export function registryBody(d: RegistryDraft, brandId: string): RegistryEntryCreate {
  let value: Record<string, unknown> = {};
  if (d.action === "RECORD") {
    if (d.registry === "consent") value = { basis: d.basis.trim(), purpose: d.purpose.trim() };
    else if (d.registry === "destination") value = { regulated: d.regulated };
    else value = { links_allowed: d.linksAllowed };
  }
  return { subject_key: d.subject.trim(), action: d.action, value, brand_id: brandId || null, note: d.note.trim() || null };
}

/** Why the review buttons of an entry are disabled (null = the backend may accept it). */
export function reviewBlock(e: RegistryEntryView, actorId: string | null): string | null {
  if (e.action === "REVOKE") return "A revocation applies at once and is not reviewed.";
  if (e.review) return `Already ${e.review.decision.toLowerCase()} by ${e.review.reviewer_id}.`;
  if (e.synthetic) return "A synthetic entry is reviewed only by a fixture; it never counts.";
  if (actorId && e.author_id === actorId) return "You recorded this entry: a different human sandbox_approver must review it (SELF_REVIEW, R16-02).";
  return null;
}

export const REGISTRY_STATUS_TEXT: Record<RegistryEntryView["status"], string> = {
  ACTIVE: "Active: approved, current, counts for W15",
  PENDING_REVIEW: "Pending review by a different human sandbox_approver; does not count yet",
  REJECTED: "Rejected by the reviewer; does not count",
  REVOCATION: "Revocation: the subject no longer counts",
  SUPERSEDED: "Superseded by a later entry",
  SYNTHETIC_NOT_COUNTED: "Synthetic: never counts",
};
