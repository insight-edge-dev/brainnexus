import { RatesView } from "../../../../src/components/m45/commercial/RatesView";
import { getApiMode } from "../../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <RatesView mode={getApiMode()} />;
}
