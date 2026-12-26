// Mission 44 (beyond RC4; sandbox, pre-T00): what the owner still has to decide.
import { DecisionsView } from "../../../src/components/m44/DecisionsView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <DecisionsView mode={getApiMode()} />;
}
