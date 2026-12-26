import { CostsView } from "../../../../src/components/m45/commercial/CostsView";
import { getApiMode } from "../../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <CostsView mode={getApiMode()} />;
}
