import { DecisionView } from "../../../src/components/m45/DecisionView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

/** One request for a decision with its evidence, options and time limit. `?client=` is for a platform administrator. */
export default async function DecisionPage({ params, searchParams }: { params: Promise<{ approvalId: string }>; searchParams: Promise<{ client?: string | string[] }> }) {
  const { approvalId } = await params;
  const { client } = await searchParams;
  return <DecisionView mode={getApiMode()} approvalId={decodeURIComponent(approvalId)} tenant={typeof client === "string" && client ? client : null} />;
}
