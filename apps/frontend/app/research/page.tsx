import { ResearchView } from "../../src/components/views/ResearchView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function ResearchPage() {
  return <ResearchView mode={getApiMode()} />;
}
