// Mission 45 (sandbox, pre-T00).
import { KnowledgeFeedView } from "../../../src/components/m45/KnowledgeFeedView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <KnowledgeFeedView mode={getApiMode()} area="platform" />;
}
