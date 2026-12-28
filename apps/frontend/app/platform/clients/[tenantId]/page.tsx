import { PlatformClientDetailView } from "../../../../src/components/m37/PlatformClientDetailView";
import { getApiMode } from "../../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default async function Page({ params }: { params: Promise<{ tenantId: string }> }) {
  const { tenantId } = await params;
  return <PlatformClientDetailView mode={getApiMode()} tenantId={decodeURIComponent(tenantId)} />;
}
