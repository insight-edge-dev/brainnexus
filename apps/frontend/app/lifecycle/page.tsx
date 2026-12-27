import { ClientReadGate } from "../../src/components/ClientReadGate";
import { GuardianView } from "../../src/components/views/GuardianView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function LifecyclePage() {
  return (
    <ClientReadGate mode={getApiMode()}>
      <GuardianView mode={getApiMode()} workflow="W28" />
    </ClientReadGate>
  );
}
