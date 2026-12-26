import { ClientReadGate } from "../../src/components/ClientReadGate";
import { PerformanceEntry } from "../../src/components/m45/ClientPerformance";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function AnalyticsPage() {
  const mode = getApiMode();
  return (
    <ClientReadGate mode={mode}>
      <PerformanceEntry mode={mode} />
    </ClientReadGate>
  );
}
