import { ClientReadGate } from "../../src/components/ClientReadGate";
import { GuardianView } from "../../src/components/views/GuardianView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function ContinuityPage() {
  return (
    <ClientReadGate mode={getApiMode()}>
      <GuardianView mode={getApiMode()} workflow="W27" />
    </ClientReadGate>
  );
}
