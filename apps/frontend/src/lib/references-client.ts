/**
 * Mission 45 (PROPOSED beyond RC4): creative references of a brand (/sandbox/v1/creative/references). What is measured,
 * recorded and decided comes from the backend; this file only names it in plain words.
 */
import type { CharacteristicsIn, DecisionIn, ReferenceIn, ReferenceOut, ReferencesOut } from "../contracts/generated";
import { sandboxGet, sandboxPost } from "./sandbox-client";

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
  describe: (id: string, body: CharacteristicsIn, key: string) => sandboxPost<ReferenceOut>(of(id, "characteristics"), body, key),
  decide: (id: string, body: DecisionIn, key: string) => sandboxPost<ReferenceOut>(of(id, "decision"), body, key),
  archive: (id: string, brand: string, key: string) => sandboxPost<ReferenceOut>(of(id, "archive"), { brand_id: brand }, key),
};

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
