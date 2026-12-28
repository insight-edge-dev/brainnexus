import { WorkspaceView } from "../../src/components/m37/WorkspaceView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <WorkspaceView mode={getApiMode()} />;
}
