import { ClientReadGate } from "../../src/components/ClientReadGate";
import { ResearchView } from "../../src/components/views/ResearchView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function ResearchPage() {
  return (
    <ClientReadGate mode={getApiMode()}>
      <ResearchView mode={getApiMode()} />
    </ClientReadGate>
  );
}
