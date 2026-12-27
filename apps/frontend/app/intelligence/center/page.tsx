// Mission 45 (sandbox, pre-T00; PROPOSED).
import { TrainingCenterView } from "../../../src/components/m45/TrainingCenter";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <TrainingCenterView mode={getApiMode()} />;
}
