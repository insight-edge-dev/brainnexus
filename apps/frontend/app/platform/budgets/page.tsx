// Mission 47 (PROPOSED ADR-0079, beyond RC4; sandbox, pre-T00): the budgets of the Super Admin.
import { BudgetsView } from "../../../src/components/m47/BudgetsView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <BudgetsView mode={getApiMode()} />;
}
