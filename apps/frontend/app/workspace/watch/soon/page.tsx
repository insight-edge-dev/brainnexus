// Mission 48 (sandbox, pre-T00): everything of this client with an end date.
import { EndsSoonView } from "../../../../src/components/m45/GuardianEndsSoon";
import { getApiMode } from "../../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <EndsSoonView mode={getApiMode()} client />;
}
