/**
 * Mission 45 (PROPOSED beyond RC4): creative references of a brand (/sandbox/v1/creative/references). What is measured,
 * recorded and decided comes from the backend; this file only names it in plain words.
 */
import type { CharacteristicsIn, DecisionIn, ReferenceIn, ReferenceOut, ReferencesOut } from "../contracts/generated";
import { SandboxApiError, sandboxGet, sandboxPost } from "./sandbox-client";

export type { ReferenceIn, ReferenceOut, ReferencesOut };

const at = "creative/references";
const ID = /^[0-9a-f-]{36}$/;
const of = (id: string, what: string) => {
  if (!ID.test(id)) throw new Error("Unknown reference.");
  return `${at}/${id}/${what}`;
};

export const referencesApi = {
  list: (brand: string) => sandboxGet<ReferencesOut>(`${at}?brand_id=${encodeURIComponent(brand)}`),
  add: (body: ReferenceIn, key: string) => sandboxPost<ReferenceOut>(at, body, key),
  /** The file itself is the body; the backend cleans and measures it, and answers with the stored, undecided logo. */
  addLogo: async (brand: string, file: Blob, f: { variant: LogoVariant; rights: string; note: string; until: string }, key: string) => {
    const q = new URLSearchParams({ brand_id: brand, variant: f.variant, rights: f.rights, rights_confirmed: "true", rights_note: f.note, ...(f.until ? { expires_on: f.until } : {}) });
    const res = await fetch(`/api/sandbox/${at}/logo?${q}`, { method: "POST", headers: { "content-type": "application/octet-stream", "Idempotency-Key": key }, body: file });
    const json = (await res.json().catch(() => null)) as (ReferenceOut & { message?: string; error_code?: string }) | null;
    if (!res.ok || !json) throw new SandboxApiError(json?.message ?? `Upload failed (HTTP ${res.status})`, res.status, json?.error_code ?? `HTTP_${res.status}`, null, false);
    return json as ReferenceOut;
  },
  describe: (id: string, body: CharacteristicsIn, key: string) => sandboxPost<ReferenceOut>(of(id, "characteristics"), body, key),
  decide: (id: string, body: DecisionIn, key: string) => sandboxPost<ReferenceOut>(of(id, "decision"), body, key),
  archive: (id: string, brand: string, key: string) => sandboxPost<ReferenceOut>(of(id, "archive"), { brand_id: brand }, key),
};

export type LogoVariant = "any" | "on_dark" | "on_light";
export const GROUNDS: Record<LogoVariant, string> = { any: "Every page", on_dark: "Dark pages", on_light: "Light pages" };
export const LOGO_RIGHTS = { own: "It belongs to the brand", licensed: "We have a licence", permission: "The owner allowed it" };
export const MAX_LOGO_BYTES = 5 * 1024 * 1024;

/** Why the logo cannot be sent yet; null when the form is complete. */
export function logoMissing(f: { file: boolean; size: number; rights: string; note: string; sure: boolean }): string | null {
  if (!f.file) return "Choose the file of the logo.";
  if (f.size > MAX_LOGO_BYTES) return "The file is larger than 5 MB.";
  if (f.rights !== "own" && f.note.trim().length < 3) return "Say which licence or whose permission allows the use.";
  return f.sure ? null : "Confirm the right to use it.";
}

export const KINDS: Record<ReferenceIn["kind"], string> = {
  logo: "Logo", palette: "Colours", typography: "Lettering", guideline: "Design guideline", social_post: "Post", carousel: "Carousel", infographic: "Infographic",
  thumbnail: "Cover picture", video: "Video", presenter: "Presenter video", example: "Finished piece",
};
export const RIGHTS: Record<ReferenceIn["rights"], string> = {
  own: "It belongs to the brand", licensed: "We have a licence", permission: "The owner allowed it", public_example: "Public example, only to look at",
};
export const PARTS: Record<string, string> = {
  light: "Light", density: "How full it is", pace: "Speed of the cuts", image_style: "Kind of pictures", composition: "Arrangement", hierarchy: "What is seen first",
  typography: "Lettering", caption_place: "Place of the captions", motion: "Movement", branding: "Presence of the brand",
};
export const FORMATS: Record<string, string> = { static: "Graphics", carousel: "Carousels", thumbnail: "Cover pictures", video: "Videos" };
export const words = (v: string) => v.replace(/_/g, " ");
export const originWord = (o: string) => (o === "measured" ? "measured in the file" : o === "recorded" ? "stated by a person" : "not known");

/** Why the form cannot be sent yet; null when it is complete. */
export function missing(f: { kind: string; title: string; file: boolean; primary: string; rights: string; note: string }): string | null {
  if (f.title.trim().length < 2) return "Give the reference a name.";
  if (!f.file && f.kind !== "palette") return "Choose a file.";
  if (!f.file && !/^#[0-9a-f]{6}$/i.test(f.primary)) return "Choose a file or give the main colour.";
  if ((f.rights === "licensed" || f.rights === "permission") && f.note.trim().length < 3) return "Say which licence or whose permission allows the use.";
  return null;
}
