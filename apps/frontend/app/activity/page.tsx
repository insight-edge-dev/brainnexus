import { ActivityView } from "../../src/components/m45/ActivityView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function ActivityPage() {
  return <ActivityView mode={getApiMode()} />;
}
