import { ClientReadGate } from "../../src/components/ClientReadGate";
import { UsageView } from "../../src/components/views/UsageView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function UsagePage() {
  return (
    <ClientReadGate mode={getApiMode()}>
      <UsageView mode={getApiMode()} />
    </ClientReadGate>
  );
}
