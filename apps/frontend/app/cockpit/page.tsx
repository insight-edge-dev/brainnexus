import { CockpitView } from "../../src/components/views/CockpitView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function CockpitPage() {
  return <CockpitView mode={getApiMode()} />;
}
