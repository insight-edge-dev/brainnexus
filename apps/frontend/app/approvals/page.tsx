import { ApprovalsView } from "../../src/components/views/ApprovalsView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function ApprovalsPage() {
  return <ApprovalsView mode={getApiMode()} />;
}
