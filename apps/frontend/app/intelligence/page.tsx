import { ClientReadGate } from "../../src/components/ClientReadGate";
import { IntelligenceView } from "../../src/components/views/IntelligenceView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function IntelligencePage() {
  return (
    <ClientReadGate mode={getApiMode()}>
      <IntelligenceView mode={getApiMode()} />
    </ClientReadGate>
  );
}
