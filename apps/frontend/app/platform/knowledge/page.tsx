// Mission 41 Lane D (operator-approved beyond RC4; sandbox, pre-T00).
import { SharedKnowledgeView } from "../../../src/components/m41ld/SharedKnowledgeView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <SharedKnowledgeView mode={getApiMode()} />;
}
