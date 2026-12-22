import { IntegrationReadinessView } from "../../../src/components/m39/IntegrationReadinessView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <IntegrationReadinessView mode={getApiMode()} />;
}
