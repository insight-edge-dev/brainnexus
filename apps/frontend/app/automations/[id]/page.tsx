import { AutomationDetailView } from "../../../src/components/m37/AutomationDetailView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <AutomationDetailView mode={getApiMode()} automationId={decodeURIComponent(id)} />;
}
