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
import { intentKey, qs } from "./multiclient-client";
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

/** Why a file is where it is, in the words of the storage policy. */
export function tierText(a: Pick<LibraryAsset, "tier" | "final_deliverable" | "upload">): string {
  if (a.tier === "MANAGED") return "Managed store";
  if (a.upload && a.upload.state !== "STORED") return a.upload.state === "QUEUED" ? "Local, upload queued" : "Local, upload not complete";
  return a.final_deliverable ? "Local (finished file)" : "Local (working file)";
}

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
