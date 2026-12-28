// Mission 45 (sandbox, pre-T00).
import { KnowledgePlaygroundView } from "../../../src/components/m45/KnowledgePlaygroundView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <KnowledgePlaygroundView mode={getApiMode()} />;
}
