import { IncidentView } from "../../../../../src/components/m45/IncidentsView";
import { getApiMode } from "../../../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default async function Page({ params, searchParams }: { params: Promise<{ incidentId: string }>; searchParams: Promise<{ client?: string | string[] }> }) {
  const { incidentId } = await params;
  const { client } = await searchParams;
  return <IncidentView mode={getApiMode()} id={decodeURIComponent(incidentId)} tenant={typeof client === "string" && client ? client : null} />;
}
