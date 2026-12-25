import { StrategyView } from "../../../src/components/m44/StrategyView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <StrategyView mode={getApiMode()} />;
}
