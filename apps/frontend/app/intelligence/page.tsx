import { IntelligenceView } from "../../src/components/views/IntelligenceView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function IntelligencePage() {
  return <IntelligenceView mode={getApiMode()} />;
}
