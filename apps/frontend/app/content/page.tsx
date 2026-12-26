import { ContentCenterView } from "../../src/components/m41/ContentCenterView";
import { CONTENT_STATUSES, type ContentStatus } from "../../src/lib/content-client";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

const many = (v: string | string[] | undefined): string[] => (v === undefined ? [] : Array.isArray(v) ? v : [v]);

/** `?status=` (repeatable), `?client=`, `?brand=` and `?platform=` preselect filters; the backend validates every value again. */
export default async function ContentPage({ searchParams }: { searchParams: Promise<Record<"status" | "client" | "brand" | "platform", string | string[] | undefined>> }) {
  const sp = await searchParams;
  const statuses = many(sp.status).filter((s): s is ContentStatus => (CONTENT_STATUSES as readonly string[]).includes(s));
  const id = (v: string | string[] | undefined) => many(v).find((c) => /^[A-Za-z0-9_.-]{1,128}$/.test(c)) ?? null;
  const client = id(sp.client), brand = id(sp.brand), platform = id(sp.platform);
  // A new filter set from a link remounts the list with that selection.
  return <ContentCenterView key={`${statuses.join(",")}|${client ?? ""}|${brand ?? ""}|${platform ?? ""}`} mode={getApiMode()} initialStatuses={statuses} initialClient={client} initialBrand={brand} initialPlatform={platform} />;
}
