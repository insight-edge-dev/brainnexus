/**
 * Mission 43: the media library of a client (GET/POST /sandbox/v1/media/library). Types come from the backend contract.
 * A Super Admin names the client (`tenant_id`); the backend records the read and refuses every change. Bytes are served
 * by the authorized media routes only: this module builds same-origin addresses, never a provider address.
 */
import type {
  LibraryAsset,
  LibraryAssetDetail,
  LibraryDuplicates,
  LibraryList,
  LibraryPurgeIn,
  LibraryReconcile,
  LibraryRegistered,
  LibraryStoreHealth,
  LibraryUploadRun,
  LibraryUploads,
  LibraryUsage,
} from "../contracts/generated";
import { humanize } from "./format";
import { intentKey, qs } from "./multiclient-client";
import { withKind } from "./property-kind";
import { SandboxApiError, sandboxGet, sandboxPost } from "./sandbox-client";

export type { LibraryAsset, LibraryAssetDetail, LibraryDuplicates, LibraryList, LibraryReconcile, LibraryStoreHealth, LibraryUploads, LibraryUsage };

export interface LibraryScope {
  /** Only when a platform administrator reads another client. */
  tenant: string | null;
  brand: string;
}
export interface LibraryFilters {
  kind?: string;
  state?: string;
  tier?: string;
  final?: string;
  held?: string;
  origin?: string;
  release?: string;
  unnamed?: string;
  q?: string;
  sort?: string;
  limit: number;
  offset: number;
}

const SHA = /^[0-9a-f]{64}$/;
const BASE = "media/library";

function asset(sha: string): string {
  if (!SHA.test(sha)) throw new SandboxApiError("Invalid asset hash.", 400, "VALIDATION_FAILED", null, false);
  return `${BASE}/assets/${sha}`;
}
const s = (x: LibraryScope) => ({ tenant_id: x.tenant, brand_id: x.brand });
const change = <T>(path: string, body: object) => sandboxPost<T>(path, body, intentKey("media-library"));

export const mediaLibraryApi = {
  list: (x: LibraryScope, f: LibraryFilters) => sandboxGet<LibraryList>(`${BASE}${qs({ ...s(x), ...f })}`),
  detail: (x: LibraryScope, sha: string) => sandboxGet<LibraryAssetDetail>(`${asset(sha)}${qs(s(x))}`),
  usage: (tenant: string | null) => sandboxGet<LibraryUsage>(`${BASE}/usage${qs({ tenant_id: tenant })}`),
  duplicates: (tenant: string | null, limit: number, offset: number) => sandboxGet<LibraryDuplicates>(`${BASE}/duplicates${qs({ tenant_id: tenant, limit, offset })}`),
  uploads: (x: LibraryScope, state: string, limit: number, offset: number) => sandboxGet<LibraryUploads>(`${BASE}/uploads${qs({ ...s(x), state, limit, offset })}`),
  store: (tenant: string | null) => sandboxGet<LibraryStoreHealth>(`${BASE}/store${qs({ tenant_id: tenant })}`),
  reconcile: (x: LibraryScope) => sandboxGet<LibraryReconcile>(`${BASE}/reconcile${qs(s(x))}`),
  runUploads: (brand: string) => change<LibraryUploadRun>(`${BASE}/uploads/run`, { brand_id: brand }),
  registerFound: (brand: string) => change<LibraryRegistered>(`${BASE}/register-found`, { brand_id: brand }),
  reusable: (brand: string, sha: string) => change<LibraryAssetDetail>(`${asset(sha)}/reusable`, { brand_id: brand }),
  madeFor: (brand: string, sha: string, property: string | null) => change<LibraryAssetDetail>(`${asset(sha)}/made-for`, { brand_id: brand, property_id: property }),
  retryUpload: (brand: string, sha: string) => change<LibraryAssetDetail>(`${asset(sha)}/retry-upload`, { brand_id: brand }),
  hold: (brand: string, sha: string, action: "PLACE" | "RELEASE", reason: string) => change<LibraryAssetDetail>(`${asset(sha)}/hold`, { brand_id: brand, action, reason }),
  purge: (body: LibraryPurgeIn, sha: string) => change<LibraryAssetDetail>(`${asset(sha)}/purge`, body),
};

/** Same-origin address of a file's bytes (scope, lifecycle and hash are checked by the backend on every read). */
export function libraryFileUrl(x: LibraryScope, sha: string, kind: "preview" | "download"): string | null {
  return SHA.test(sha) ? `/api/sandbox/creative/assets/${sha}/${kind}${qs(s(x))}` : null;
}

/** null means the size was never recorded: "not reported", which is not the same as zero bytes. */
export function bytesText(n: number | null | undefined): string {
  if (n === null || n === undefined) return "not reported";
  if (n < 1024) return `${n} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let v = n / 1024;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i += 1;
  }
  return `${v < 10 ? v.toFixed(1) : Math.round(v)} ${units[i]}`;
}

const ROLE_NAME: Record<string, string> = {
  video: "Video", static: "Image", static_image: "Image", static_creative: "Image", slide: "Slide", thumbnail: "Cover image", poster: "Poster frame", preview: "Preview",
  srt: "Captions (SRT)", vtt: "Captions (VTT)", audio_mix: "Audio track", storyboard: "Storyboard", manifest: "Production record", voiceover_script: "Voiceover script",
  voiceover_placeholder: "Narration placeholder", video_joined: "Joined scenes, no sound", scene_keyframe: "Scene frame",
  presenter_segment: "Presenter video", presenter_timeline: "Presenter timeline", presenter_timeline_srt: "Presenter captions (SRT)", presenter_timeline_vtt: "Presenter captions (VTT)",
  presenter_timeline_manifest: "Presenter record", audio: "Audio track",
  "layer:artwork": "Artwork layer", "layer:background": "Background layer", "layer:chart": "Chart layer", "layer:surface": "Surface layer", "layer:typography": "Text layer",
};

/** The name of a file's purpose: "thumbnail_9x16" reads "Cover image (9:16)", "slide_2" reads "Slide 2". */
export function roleName(role: string): string {
  const v = /^(slide|thumbnail)_(\d+)(x\d+)?$/.exec(role);
  if (v) return v[3] ? `${ROLE_NAME[v[1]]} (${v[2]}${v[3].replace("x", ":")})` : `${ROLE_NAME[v[1]]} ${Number(v[2])}`;
  return ROLE_NAME[role] ?? humanize(role);
}

/**
 * What a person calls this file: what it is, which slide or scene and shape (read from its technical name), and the
 * content it was made for. A file whose purpose is not known keeps the name it was stored with.
 */
export function fileName(a: Pick<LibraryAsset, "asset_role" | "label" | "sha256"> & { content?: LibraryAsset["content"] }): string {
  const own = a.label || `${a.sha256.slice(0, 12)}…`;
  const what = a.asset_role ? ROLE_NAME[a.asset_role] : undefined;
  if (!what) return own;
  const unit = /\bu(\d{2})_(\d+x\d+)\b/.exec(a.label);
  const scene = /\bs(\d{2})-/.exec(a.label);
  const nth = unit ? ` ${Number(unit[1])}` : scene ? ` ${Number(scene[1])}` : "";
  const part = a.asset_role === "slide" || a.asset_role === "scene_keyframe" ? nth : unit && a.asset_role?.startsWith("layer:") ? `, picture${nth}` : "";
  const shape = unit ? ` (${unit[2].replace("x", ":")})` : "";
  return `${what}${part}${shape}${a.content?.title ? ` · ${a.content.title}` : ""}`;
}

/** Why a file is where it is, in the words of the storage policy. */
export function tierText(a: Pick<LibraryAsset, "tier" | "final_deliverable" | "upload">): string {
  if (a.tier === "MANAGED") return "Managed store";
  if (a.upload && a.upload.state !== "STORED") return a.upload.state === "QUEUED" ? "Local, upload queued" : "Local, upload not complete";
  return a.final_deliverable ? "Local (finished file)" : "Local (working file)";
}

/** For which page or channel a file was made; a file nobody has named says so. */
export const placeText = (m: LibraryAsset["made_for"]): string => (!m ? "Page or channel not named" : m.property_id ? withKind(m.property_name ?? m.property_id, m.property_kind) : "The whole brand");
const BASIS = { work: "named by the work that made it", only_property: "the only one of this brand", made_from: "named by the files it was made from", person: "named by" } as const;
export const basisText = (m: NonNullable<LibraryAsset["made_for"]>): string => (m.basis === "person" ? `${BASIS.person} ${m.named_by}` : BASIS[m.basis]);

export const LIBRARY_ERROR_TEXT: Record<string, string> = {
  ASSET_IN_USE: "Current content uses this file. Cancel or replace that content first.",
  LEGAL_HOLD: "This file is under a legal hold. Release the hold first.",
  RIGHTS_NOT_CLEARED: "The rights to this file are not cleared, so it cannot be kept as a reusable asset.",
  MANAGED_STORE_NOT_SELECTED: "No managed media store is selected. Files stay on local storage.",
  CLOUDINARY_NOT_AUTHORIZED: "The managed media store is not authorized for this client.",
  UPLOAD_RUN_ACTIVE: "Another upload run of this brand is in progress. Try again when it is finished.",
  CONFIRMATION_MISMATCH: "The typed characters do not match the hash of the file.",
  CLIENT_READ_ONLY: "Only the client's own team changes its media library.",
};

/** A stored file's technical name as a person would say it. The page shows the stored name beside the details. */
export function storedName(label: string | null | undefined): string {
  const t = (label ?? "").trim();
  if (!t) return "File without a name";
  if (/^capability run\b/i.test(t)) return "Record of a working step";
  if (/^PROVIDER-GENERATED audio\b/.test(t)) return "Voice made by an AI service";
  if (/^SYNTHETIC voiceover placeholder\b/.test(t)) return "Narration placeholder (a tone, no voice)";
  const s = t
    .replace(/\b(?:bf|prod)-[0-9a-f]{8,}\b[\w-]*\s*/g, "")
    .replace(/\s*\((?:SYNTHETIC|PROPOSED|composed scene|includes AI-generated media)[^)]*\)/g, "")
    .replace(/^SYNTHETIC\s+/, "")
    .replace(/\bs(\d{2})-[a-z_]+ (?:shot [a-z]|key frame) at (\d+) ms/, (_, n: string, ms: string) => `scene ${Number(n)}, picture at ${(Number(ms) / 1000).toFixed(1)} s`)
    .replace(/\bu(\d{2})_(\d+)x(\d+)\b/, (_, n: string, w: string, h: string) => `${Number(n)} (${w}:${h})`)
    .replace(/\s*\bproposed(?:\.[a-z0-9_]+)+/g, "")
    .replace(/_/g, " ")
    .trim();
  return s ? s[0].toUpperCase() + s.slice(1) : "File without a name";
}

const RIGHTS: Record<string, string> = { SYNTHETIC: "test data", UNKNOWN: "rights not decided", CLEARED: "rights cleared" };
export const rightsWord = (s: string | null | undefined): string => RIGHTS[s ?? "UNKNOWN"] ?? `rights: ${humanize(s).toLowerCase()}`;
