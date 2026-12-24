import { ClientReadGate } from "../../src/components/ClientReadGate";
import { PlatformsView } from "../../src/components/views/PlatformsView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function PlatformsPage() {
  const mode = getApiMode();
  return (
    <ClientReadGate mode={mode}>
      <PlatformsView mode={mode} />
    </ClientReadGate>
  );
}
