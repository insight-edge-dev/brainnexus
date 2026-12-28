import { MediaLibraryView } from "../../../src/components/m43/MediaLibraryView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function MediaLibraryPage() {
  return <MediaLibraryView mode={getApiMode()} />;
}
