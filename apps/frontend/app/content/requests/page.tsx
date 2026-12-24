import { ContentRequestsView } from "../../../src/components/m43/ContentRequestsView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function ContentRequestsPage() {
  return <ContentRequestsView mode={getApiMode()} />;
}
