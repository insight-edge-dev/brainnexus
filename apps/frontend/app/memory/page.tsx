import { ClientReadGate } from "../../src/components/ClientReadGate";
import { MemoryView } from "../../src/components/views/MemoryView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function MemoryPage() {
  return (
    <ClientReadGate mode={getApiMode()}>
      <MemoryView mode={getApiMode()} />
    </ClientReadGate>
  );
}
