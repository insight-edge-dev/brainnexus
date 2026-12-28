// Mission 45 (sandbox, pre-T00): where alerts go.
import { ReceiversView } from "../../../../src/components/m45/GuardianProviders";
import { getApiMode } from "../../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <ReceiversView mode={getApiMode()} />;
}
