import { ClientReadGate } from "../../../src/components/ClientReadGate";
import { CreativeDnaView } from "../../../src/components/creative-lab/CreativeDnaView";
import { getApiMode } from "../../../src/lib/mode";

// Mission 41 Lane C (operator-approved beyond RC4): Creative DNA library.
export const dynamic = "force-dynamic";

export default function CreativeDnaPage() {
  return (
    <ClientReadGate mode={getApiMode()}>
      <CreativeDnaView mode={getApiMode()} />
    </ClientReadGate>
  );
}
