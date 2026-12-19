import { AnalyticsView } from "../../src/components/views/AnalyticsView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function AnalyticsPage() {
  return <AnalyticsView mode={getApiMode()} />;
}
