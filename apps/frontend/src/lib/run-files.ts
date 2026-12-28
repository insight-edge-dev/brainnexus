/** Mission 44: the stored files of an execution as items of the shared viewer. A file of the content item is read through
 * that item; a working file (a layer, a provider's original, a render job's output) through the media library. */
import type { StepAsset } from "../contracts/generated";
import type { ViewerItem } from "../components/m43/MediaViewer";
import { captionFile } from "./captions";
import { contentApi, contentMediaUrl } from "./content-client";
import { humanize } from "./format";
import { libraryFileUrl, roleName } from "./media-library-client";

export interface FileScope {
  contentId: string | null;
  tenant: string | null;
  brand: string;
}

export const fileKind = (mime: string | null): string => {
  const t = (mime ?? "").split("/")[0];
  return ["image", "video", "audio"].includes(t) ? t : "document";
};
export const stepFileName = (f: Pick<StepAsset, "role" | "mime_type">): string => (f.role ? roleName(f.role) : humanize((f.mime_type ?? "").split("/")[0] || "working file"));

export function stepItem(f: StepAsset, at: FileScope, all: readonly StepAsset[] = []): ViewerItem {
  const inContent = f.in_content !== false && !!at.contentId;
  const url = (sha: string, k: "preview" | "download") => (inContent ? contentMediaUrl(at.contentId as string, sha, k, at.tenant) : libraryFileUrl({ tenant: at.tenant, brand: at.brand }, sha, k));
  const kind = fileKind(f.mime_type);
  const text = at.contentId ? (sha: string) => () => contentApi.text(at.contentId as string, sha, at.tenant) : null;
  const words = kind === "video" || kind === "audio" ? captionFile(all.filter((x) => x.in_content !== false)) : null;
  const still = kind === "video" ? all.find((x) => x.in_content !== false && x.role === "poster") : undefined;
  return {
    id: f.sha256,
    label: stepFileName(f),
    kind,
    mime: f.mime_type,
    url: kind === "document" ? null : url(f.sha256, "preview"),
    downloadUrl: url(f.sha256, "download"),
    poster: still ? url(still.sha256, "preview") : null,
    loadText: inContent && text ? text(f.sha256) : undefined,
    captions: words && text && f.role !== "poster" ? { label: "Captions", load: text(words.sha256) } : null,
    media_status: f.media_status,
    synthetic: f.synthetic,
  };
}

/** Slides in their order, then what can be seen or heard as the backend lists it, then records and other documents. */
export function viewingOrder<T extends { role: string | null; mime_type: string | null }>(files: readonly T[]): T[] {
  const slide = (f: T) => Number(/^slide_(\d+)$/.exec(f.role ?? "")?.[1] ?? (fileKind(f.mime_type) === "document" ? 1e6 : 1e5));
  return files.map((f, i) => ({ f, i })).sort((a, b) => slide(a.f) - slide(b.f) || a.i - b.i).map((x) => x.f);
}

/** The library page opened on one file. */
export function libraryHref(sha: string, tenant: string | null, brand: string | null): string {
  const p = new URLSearchParams({ file: sha });
  if (tenant) p.set("tenant", tenant);
  if (brand) p.set("brand", brand);
  return `/media/library?${p.toString()}`;
}
