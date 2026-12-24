import { OperationsView } from "../../src/components/m43/OperationsView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function OperationsPage() {
  return <OperationsView mode={getApiMode()} />;
}
