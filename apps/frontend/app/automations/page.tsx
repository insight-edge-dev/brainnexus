import { AutomationsView } from "../../src/components/m37/AutomationsView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <AutomationsView mode={getApiMode()} />;
}
