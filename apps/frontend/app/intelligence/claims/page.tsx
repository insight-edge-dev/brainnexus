// Mission 45 (sandbox, pre-T00).
import { ClaimsView } from "../../../src/components/m45/ClaimsView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <ClaimsView mode={getApiMode()} />;
}
