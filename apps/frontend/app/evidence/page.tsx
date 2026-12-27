import { ClientReadGate } from "../../src/components/ClientReadGate";
import { EvidenceView } from "../../src/components/views/EvidenceView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function EvidencePage() {
  return (
    <ClientReadGate mode={getApiMode()}>
      <EvidenceView mode={getApiMode()} />
    </ClientReadGate>
  );
}
