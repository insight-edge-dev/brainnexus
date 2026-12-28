// Mission 45 (sandbox, pre-T00).
import { AgentKnowledgeView } from "../../../src/components/m45/AgentKnowledgeView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <AgentKnowledgeView mode={getApiMode()} />;
}
