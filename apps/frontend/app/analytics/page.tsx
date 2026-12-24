import { ClientReadGate } from "../../src/components/ClientReadGate";
import { AnalyticsView } from "../../src/components/views/AnalyticsView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function AnalyticsPage() {
  const mode = getApiMode();
  return (
    <ClientReadGate mode={mode}>
      <AnalyticsView mode={mode} />
    </ClientReadGate>
  );
}
