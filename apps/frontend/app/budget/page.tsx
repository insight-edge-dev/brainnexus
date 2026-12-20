import { BudgetView } from "../../src/components/views/BudgetView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function BudgetPage() {
  return <BudgetView mode={getApiMode()} />;
}
