import { ApplicationsView } from "../../../../src/components/m45/commercial/ApplicationsView";
import { getApiMode } from "../../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <ApplicationsView mode={getApiMode()} />;
}
