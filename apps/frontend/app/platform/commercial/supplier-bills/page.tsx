import { SupplierBillsView } from "../../../../src/components/m45/commercial/SupplierBillsView";
import { getApiMode } from "../../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <SupplierBillsView mode={getApiMode()} />;
}
