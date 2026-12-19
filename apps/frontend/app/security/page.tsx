import { SecurityView } from "../../src/components/views/SecurityView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function SecurityPage() {
  return <SecurityView mode={getApiMode()} />;
}
