// Mission 43 (operator OP-11, beyond RC4; sandbox, pre-T00): which provider does which production step.
import { ProviderSelectionView } from "../../../src/components/m43/ProviderSelectionView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <ProviderSelectionView mode={getApiMode()} />;
}
