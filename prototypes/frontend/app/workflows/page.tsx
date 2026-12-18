import { WorkflowsView } from "../../src/components/views/WorkflowsView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function WorkflowsPage() {
  return <WorkflowsView mode={getApiMode()} />;
}
