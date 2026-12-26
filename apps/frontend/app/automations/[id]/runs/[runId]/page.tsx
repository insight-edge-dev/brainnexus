import { RunDetailView } from "../../../../../src/components/m38/RunDetailView";
import { getApiMode } from "../../../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default async function Page({ params }: { params: Promise<{ id: string; runId: string }> }) {
  const { id, runId } = await params;
  return <RunDetailView mode={getApiMode()} automationId={decodeURIComponent(id)} runId={decodeURIComponent(runId)} />;
}
