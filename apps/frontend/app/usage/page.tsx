import { UsageView } from "../../src/components/views/UsageView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function UsagePage() {
  return <UsageView mode={getApiMode()} />;
}
