import { ClientReadGate } from "../../src/components/ClientReadGate";
import { CockpitView } from "../../src/components/views/CockpitView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function CockpitPage() {
  const mode = getApiMode();
  return (
    <ClientReadGate mode={mode}>
      <CockpitView mode={mode} />
    </ClientReadGate>
  );
}
