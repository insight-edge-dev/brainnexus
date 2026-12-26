import { ReleaseView } from "../../../src/components/m44/PlatformOriginViews";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <ReleaseView mode={getApiMode()} />;
}
