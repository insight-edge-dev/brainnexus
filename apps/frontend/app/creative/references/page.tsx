import { ClientReadGate } from "../../../src/components/ClientReadGate";
import { ReferencesView } from "../../../src/components/m45/ReferencesView";
import { getApiMode } from "../../../src/lib/mode";

// Mission 45 (PROPOSED beyond RC4): references of a brand and what the Creative Director takes from them.
export const dynamic = "force-dynamic";

export default function CreativeReferencesPage() {
  return (
    <ClientReadGate mode={getApiMode()}>
      <ReferencesView mode={getApiMode()} />
    </ClientReadGate>
  );
}
