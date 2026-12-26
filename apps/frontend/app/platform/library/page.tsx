// Mission 45 (sandbox, pre-T00).
import { KnowledgeLibraryView } from "../../../src/components/m45/KnowledgeLibraryView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <KnowledgeLibraryView mode={getApiMode()} area="platform" />;
}
