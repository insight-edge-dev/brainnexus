import { PromptsView } from "../../src/components/views/PromptsView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function PromptsPage() {
  return <PromptsView mode={getApiMode()} />;
}
