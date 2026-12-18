import { StudioView } from "../../src/components/views/StudioView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function StudioPage() {
  return <StudioView mode={getApiMode()} />;
}
