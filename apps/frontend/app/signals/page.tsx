// Mission 47 (PROPOSED ADR-0081, beyond RC4; sandbox, pre-T00): trading signals of a brand.
import { SignalsView } from "../../src/components/m47/SignalsView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <SignalsView mode={getApiMode()} />;
}
