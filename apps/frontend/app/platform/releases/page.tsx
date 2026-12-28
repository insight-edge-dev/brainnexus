import { ReleasesView } from "../../../src/components/m47/ReleasesView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <ReleasesView mode={getApiMode()} />;
}
