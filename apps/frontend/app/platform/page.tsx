import { PlatformOverviewView } from "../../src/components/m37/PlatformOverviewView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <PlatformOverviewView mode={getApiMode()} />;
}
