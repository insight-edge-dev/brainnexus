import { AiGovernanceView } from "../../../src/components/m47/AiGovernanceView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <AiGovernanceView mode={getApiMode()} />;
}
