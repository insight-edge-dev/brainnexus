// Mission 48 (sandbox, pre-T00): everything with an end date, of the platform and of every client.
import { EndsSoonView } from "../../../../src/components/m45/GuardianEndsSoon";
import { getApiMode } from "../../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <EndsSoonView mode={getApiMode()} />;
}
