// Mission 47 (beyond RC4; sandbox, pre-T00): the sentences that must stand on a piece, by subject and language.
import { ComplianceNoticesView } from "../../../src/components/m47/ComplianceNoticesView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <ComplianceNoticesView mode={getApiMode()} />;
}
