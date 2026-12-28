import { ClientReadGate } from "../../src/components/ClientReadGate";
import { HandoffsView } from "../../src/components/views/HandoffsView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function HandoffsPage() {
  return (
    <ClientReadGate mode={getApiMode()}>
      <HandoffsView mode={getApiMode()} />
    </ClientReadGate>
  );
}
