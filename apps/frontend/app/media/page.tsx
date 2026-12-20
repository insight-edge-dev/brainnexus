import { MediaView } from "../../src/components/views/MediaView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function MediaPage() {
  return <MediaView mode={getApiMode()} />;
}
