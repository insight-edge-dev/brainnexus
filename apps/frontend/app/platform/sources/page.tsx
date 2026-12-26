// Mission 45 (sandbox, pre-T00).
import { SourceManagerView } from "../../../src/components/m45/SourceManagerView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <SourceManagerView mode={getApiMode()} area="platform" />;
}
