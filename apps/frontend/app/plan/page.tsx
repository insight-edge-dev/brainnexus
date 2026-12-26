import { MyPlanView } from "../../src/components/m45/commercial/MyPlanView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <MyPlanView mode={getApiMode()} />;
}
