import { EvidenceView } from "../../src/components/views/EvidenceView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function EvidencePage() {
  return <EvidenceView mode={getApiMode()} />;
}
