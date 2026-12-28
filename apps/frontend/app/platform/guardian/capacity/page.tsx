// Mission 45 (sandbox, pre-T00): server and workers.
import { GuardianOverviewView } from "../../../../src/components/m45/GuardianOverview";
import { getApiMode } from "../../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <GuardianOverviewView mode={getApiMode()} server />;
}
