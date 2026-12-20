import { ProductionView } from "../../src/components/views/ProductionView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function ProductionPage() {
  return <ProductionView mode={getApiMode()} />;
}
