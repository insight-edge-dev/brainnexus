import { OwnPostsView } from "../../../src/components/m45/OwnPosts";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function OwnPostsPage() {
  return <OwnPostsView mode={getApiMode()} />;
}
