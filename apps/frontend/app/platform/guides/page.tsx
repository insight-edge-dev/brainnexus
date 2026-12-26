// Mission 45 (sandbox, pre-T00).
import { SubjectGuidesView } from "../../../src/components/m45/SubjectGuidesView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <SubjectGuidesView mode={getApiMode()} area="platform" />;
}
