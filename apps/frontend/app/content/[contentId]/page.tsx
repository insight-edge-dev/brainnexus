import { ContentDetailView } from "../../../src/components/m41/ContentDetailView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

/** `?tenant=` addresses a client for a platform administrator (the backend re-checks it); `?version=` picks a version. */
export default async function ContentItemPage({
  params,
  searchParams,
}: {
  params: Promise<{ contentId: string }>;
  searchParams: Promise<{ tenant?: string | string[]; version?: string | string[] }>;
}) {
  const { contentId } = await params;
  const sp = await searchParams;
  const tenant = typeof sp.tenant === "string" && sp.tenant ? sp.tenant : null;
  const raw = typeof sp.version === "string" ? Number(sp.version) : NaN;
  const version = Number.isInteger(raw) && raw >= 1 ? raw : null;
  return <ContentDetailView mode={getApiMode()} contentId={decodeURIComponent(contentId)} tenant={tenant} version={version} />;
}
