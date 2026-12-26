import { ExecutionHistoryView } from "../../src/components/m43/ExecutionHistoryView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <ExecutionHistoryView mode={getApiMode()} />;
}
