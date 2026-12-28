// Mission 45 (sandbox, pre-T00): approvals and rights that ended.
import { EndingsView } from "../../../../src/components/m45/GuardianLanes";
import { getApiMode } from "../../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <EndingsView mode={getApiMode()} client />;
}
