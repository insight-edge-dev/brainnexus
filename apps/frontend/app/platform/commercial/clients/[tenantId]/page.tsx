import { ClientAccountView } from "../../../../../src/components/m45/commercial/ClientAccountView";
import { getApiMode } from "../../../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default async function Page({ params }: { params: Promise<{ tenantId: string }> }) {
  const { tenantId } = await params;
  return <ClientAccountView mode={getApiMode()} tenantId={decodeURIComponent(tenantId)} />;
}
