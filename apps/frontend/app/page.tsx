import { HomeView } from "../src/components/m41/HomeView";
import { getApiMode } from "../src/lib/mode";

export const dynamic = "force-dynamic";

export default function DashboardPage() {
  return <HomeView mode={getApiMode()} />;
}
