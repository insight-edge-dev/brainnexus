import { ClientReadGate } from "../../src/components/ClientReadGate";
import { ProductionView } from "../../src/components/views/ProductionView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function ProductionPage() {
  return (
    <ClientReadGate mode={getApiMode()}>
      <ProductionView mode={getApiMode()} />
    </ClientReadGate>
  );
}
