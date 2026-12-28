// Mission 45 (PROPOSED ADR-0076, beyond RC4; sandbox, pre-T00): a client's money for real AI content.
import { SpendingView } from "../../src/components/m45/SpendingView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <SpendingView mode={getApiMode()} />;
}
