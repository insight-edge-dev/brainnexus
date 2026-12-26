// Mission 41 Lane D (operator-approved beyond RC4; sandbox, pre-T00).
import { KnowledgeLevelsView } from "../../../src/components/m41ld/KnowledgeLevelsView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <KnowledgeLevelsView mode={getApiMode()} />;
}
