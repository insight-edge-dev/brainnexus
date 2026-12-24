// Mission 43 (operator-approved beyond RC4; sandbox, pre-T00): Central Brain monitor.
import { BrainMonitorView } from "../../../src/components/m43/BrainMonitorView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <BrainMonitorView mode={getApiMode()} />;
}
