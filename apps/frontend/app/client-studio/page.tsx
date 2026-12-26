import { ClientSelectionsView } from "../../src/components/m45/ClientSelections";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function ClientStudioPage() {
  return <ClientSelectionsView mode={getApiMode()} />;
}
