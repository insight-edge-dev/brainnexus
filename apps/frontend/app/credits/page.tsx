import { ClientReadGate } from "../../src/components/ClientReadGate";
import { CreditsView } from "../../src/components/views/CreditsView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function CreditsPage() {
  return (
    <ClientReadGate mode={getApiMode()}>
      <CreditsView mode={getApiMode()} />
    </ClientReadGate>
  );
}
