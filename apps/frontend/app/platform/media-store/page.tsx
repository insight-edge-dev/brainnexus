// Mission 47 (beyond RC4; sandbox, pre-T00): the second place of finished media on a server.
import { MediaStoreView } from "../../../src/components/m47/MediaStoreView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <MediaStoreView mode={getApiMode()} />;
}
