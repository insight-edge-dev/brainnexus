// Mission 48 (sandbox, pre-T00; PROPOSED ADR-0089, beyond RC4): Intelligence Overview, the first of the twenty screens.
import { CompanyPage } from "../../../src/components/m48/CompanyPages";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <CompanyPage mode={getApiMode()} screen="overview" />;
}
