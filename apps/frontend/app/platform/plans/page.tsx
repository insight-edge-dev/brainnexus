import { PlatformPlansView } from "../../../src/components/m37/PlatformPlansView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <PlatformPlansView mode={getApiMode()} />;
}
