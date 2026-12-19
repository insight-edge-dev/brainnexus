import { PolicyView } from "../../src/components/views/PolicyView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function PolicyPage() {
  return <PolicyView mode={getApiMode()} />;
}
