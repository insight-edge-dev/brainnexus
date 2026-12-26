// Mission 45 (sandbox, pre-T00): what ends or must be renewed.
import { RenewalsView } from "../../../../src/components/m45/GuardianRenewals";
import { getApiMode } from "../../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <RenewalsView mode={getApiMode()} />;
}
