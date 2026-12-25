import { PlatformStrategiesView } from "../../../src/components/m44/PlatformOriginViews";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <PlatformStrategiesView mode={getApiMode()} />;
}
