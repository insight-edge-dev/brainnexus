import { PricesView } from "../../../../src/components/m45/commercial/PricesView";
import { getApiMode } from "../../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <PricesView mode={getApiMode()} />;
}
