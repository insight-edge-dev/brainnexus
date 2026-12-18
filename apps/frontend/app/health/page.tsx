import { HealthView } from "../../src/components/views/HealthView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function HealthPage() {
  return <HealthView mode={getApiMode()} />;
}
