import { PublishedLibraryView } from "../../../src/components/m41/PublishedLibraryView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function PublishedLibraryPage() {
  return <PublishedLibraryView mode={getApiMode()} />;
}
