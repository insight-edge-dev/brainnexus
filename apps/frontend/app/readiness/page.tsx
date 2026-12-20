import { ReadinessView } from "../../src/components/views/ReadinessView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function ReadinessPage() {
  return <ReadinessView mode={getApiMode()} />;
}
