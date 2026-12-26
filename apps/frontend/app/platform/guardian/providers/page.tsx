// Mission 45 (sandbox, pre-T00): balances and errors of the providers.
import { ProviderHealthView } from "../../../../src/components/m45/GuardianProviders";
import { getApiMode } from "../../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <ProviderHealthView mode={getApiMode()} />;
}
