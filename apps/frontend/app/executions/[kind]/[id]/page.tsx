import { notFound } from "next/navigation";
import { ExecutionView } from "../../../../src/components/m43/ExecutionView";
import type { ExecutionKind } from "../../../../src/lib/executions-client";
import { getApiMode } from "../../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default async function Page({ params }: { params: Promise<{ kind: string; id: string }> }) {
  const { kind, id } = await params;
  if (!["automation", "production", "workflow"].includes(kind)) notFound();
  return <ExecutionView mode={getApiMode()} kind={kind as ExecutionKind} id={decodeURIComponent(id)} />;
}
