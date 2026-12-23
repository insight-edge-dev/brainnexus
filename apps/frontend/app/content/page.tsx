import { ContentCenterView } from "../../src/components/m41/ContentCenterView";
import { CONTENT_STATUSES, type ContentStatus } from "../../src/lib/content-client";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

const many = (v: string | string[] | undefined): string[] => (v === undefined ? [] : Array.isArray(v) ? v : [v]);

/** `?status=` (repeatable) and `?client=` preselect filters; the backend validates every value again. */
export default async function ContentPage({ searchParams }: { searchParams: Promise<{ status?: string | string[]; client?: string | string[] }> }) {
  const sp = await searchParams;
  const statuses = many(sp.status).filter((s): s is ContentStatus => (CONTENT_STATUSES as readonly string[]).includes(s));
  const client = many(sp.client).find((c) => /^[A-Za-z0-9_.-]{1,128}$/.test(c)) ?? null;
  // A new filter set from a link remounts the list with that selection.
  return <ContentCenterView key={`${statuses.join(",")}|${client ?? ""}`} mode={getApiMode()} initialStatuses={statuses} initialClient={client} />;
}
