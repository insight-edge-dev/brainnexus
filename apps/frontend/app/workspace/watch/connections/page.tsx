// Mission 45 (sandbox, pre-T00): the connections of a client.
import { ConnectionsView } from "../../../../src/components/m45/GuardianLanes";
import { getApiMode } from "../../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <ConnectionsView mode={getApiMode()} client />;
}
