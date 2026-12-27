import { ClientReadGate } from "../../src/components/ClientReadGate";
import { BudgetView } from "../../src/components/views/BudgetView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function BudgetPage() {
  return (
    <ClientReadGate mode={getApiMode()}>
      <BudgetView mode={getApiMode()} />
    </ClientReadGate>
  );
}
