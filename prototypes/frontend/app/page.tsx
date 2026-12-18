import { DashboardView } from "../src/components/views/DashboardView";
import { getApiMode } from "../src/lib/mode";

export const dynamic = "force-dynamic";

export default function DashboardPage() {
  return <DashboardView mode={getApiMode()} />;
}
