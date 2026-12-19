import { PipelineView } from "../../src/components/views/PipelineView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function PipelinePage() {
  return <PipelineView mode={getApiMode()} />;
}
