import { DemoRunsView } from "../../src/components/views/DemoRunsView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function DemoPage() {
  return <DemoRunsView mode={getApiMode()} />;
}
