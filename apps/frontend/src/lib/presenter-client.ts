/**
 * Presenter clips of a brand (/sandbox/v1/creative/video/presenter/jobs*): client and wording. A clip is ordered with a piece, so there
 * is no order here. Links exist only for stored files the backend named; nothing is estimated or filled in on this side.
 */
import type { PresenterCancelResponse, PresenterJob, PresenterJobList } from "../contracts/generated";
import { assetDownloadUrl, assetPreviewUrl } from "./creative-client";
import { intentKey } from "./multiclient-client";
import { reasonText } from "./plain-text";
import { sandboxGet, sandboxPost } from "./sandbox-client";

export type { PresenterJob, PresenterJobList };

export const presenterApi = {
  jobs: (brandId: string) => sandboxGet<PresenterJobList>(`creative/video/presenter/jobs?brand_id=${encodeURIComponent(brandId)}&limit=20`),
  cancel: (brandId: string, jobId: string) =>
    sandboxPost<PresenterCancelResponse>(`creative/video/presenter/jobs/${encodeURIComponent(jobId)}/cancel`, { brand_id: brandId }, intentKey("presenter-clip-cancel")),
};

export type ClipView = { label: string; detail: string; terminal: boolean; cancellable: boolean; /** what is missing is a right */ rights: boolean };

/** One wording per state of the backend; a state is never guessed. */
export function clipView(job: Pick<PresenterJob, "state" | "synthetic" | "failure_code" | "hold_reason" | "cancel_requested_at">): ClipView {
  const why = job.hold_reason || job.failure_code || "";
  const said = why ? `${reasonText(why).replace(/^./, (c) => c.toUpperCase()).replace(/\.$/, "")}.` : "";
  const of = (label: string, detail: string, more: Partial<ClipView> = {}): ClipView => ({ label, detail, terminal: false, cancellable: false, rights: false, ...more });
  switch (job.state) {
    case "COMPLETED":
      return of("Finished", job.synthetic ? "A practice clip made here: no presenter was filmed and no service was asked." : "The clip is stored. It is not published by itself.", { terminal: true });
    case "HELD":
      return of("Held", `Nothing was sent. ${said || "A check held it."}`, { cancellable: true, rights: /CONSENT|RIGHT/i.test(why) });
    case "REFUSED":
      return of("Not sent", `Nothing was sent and nothing counts. ${said}`.trim(), { cancellable: true, rights: /CONSENT|RIGHT/i.test(why) });
    case "FAILED":
      return of("Failed", said || "The clip could not be made.", { terminal: true });
    case "CANCELLED":
      return of("Given up", "This clip is not used.", { terminal: true });
    case "UNCERTAIN":
      return of("Outcome not known", `It is not known whether the clip was made. It is looked up and never ordered a second time. ${said}`.trim(), { cancellable: !job.cancel_requested_at });
    case "SUBMITTED":
    case "PROCESSING":
      return job.cancel_requested_at
        ? of("Being given up", "The clip will not be used. The service may still finish it, and then it counts.")
        : of(job.state === "SUBMITTED" ? "Ordered" : "Being made", "The service is making the clip.", { cancellable: true });
    default:
      return of("Being sent", "The order is on its way.");
  }
}

/** The most the service may charge. Microcredits: 1,000,000 = 1 USD. Shown only when the backend tells it to this person. */
export function costText(micro: number, synthetic: boolean): string {
  const usd = `$${(micro / 1_000_000).toFixed(2)}`;
  return synthetic ? `${usd} in test credits (simulated; no spend)` : `at most ${usd}`;
}

export type JobLinks = { preview: string | null; download: string | null; thumbnail: string | null; captions: string | null };

export function jobLinks(brandId: string, job: Pick<PresenterJob, "asset_sha256" | "thumbnail_sha256" | "captions_sha256">): JobLinks {
  return {
    preview: job.asset_sha256 ? assetPreviewUrl(brandId, job.asset_sha256) : null,
    download: job.asset_sha256 ? assetDownloadUrl(brandId, job.asset_sha256) : null,
    thumbnail: job.thumbnail_sha256 ? assetPreviewUrl(brandId, job.thumbnail_sha256) : null,
    captions: job.captions_sha256 ? assetDownloadUrl(brandId, job.captions_sha256) : null,
  };
}
