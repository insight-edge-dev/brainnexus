import { ClientReadGate } from "../../src/components/ClientReadGate";
import { RunsView } from "../../src/components/views/RunsView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function RunsPage() {
  return (
    <ClientReadGate mode={getApiMode()}>
      <RunsView mode={getApiMode()} />
    </ClientReadGate>
  );
}
