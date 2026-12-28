// Mission 47 (PROPOSED ADR-0081, beyond RC4; sandbox, pre-T00): countries, licences and market prices for financial content.
import { FinanceView } from "../../../src/components/m47/FinanceView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <FinanceView mode={getApiMode()} />;
}
