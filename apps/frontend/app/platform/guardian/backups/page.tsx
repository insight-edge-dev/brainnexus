// Mission 45 (sandbox, pre-T00): backups and restore checks.
import { BackupsView } from "../../../../src/components/m45/GuardianProviders";
import { getApiMode } from "../../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <BackupsView mode={getApiMode()} />;
}
