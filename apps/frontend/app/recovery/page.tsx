import { RecoveryView } from "../../src/components/views/RecoveryView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function RecoveryPage() {
  return <RecoveryView mode={getApiMode()} />;
}
