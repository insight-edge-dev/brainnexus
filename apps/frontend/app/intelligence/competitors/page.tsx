// Mission 45 (sandbox, pre-T00).
import { CompetitorsView } from "../../../src/components/m45/CompetitorsView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <CompetitorsView mode={getApiMode()} />;
}
