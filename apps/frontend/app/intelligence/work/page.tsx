// Mission 45 (sandbox, pre-T00).
import { WorkRegistryView } from "../../../src/components/m45/WorkRegistryView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <WorkRegistryView mode={getApiMode()} />;
}
