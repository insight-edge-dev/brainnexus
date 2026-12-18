import { PlatformsView } from "../../src/components/views/PlatformsView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function PlatformsPage() {
  return <PlatformsView mode={getApiMode()} />;
}
