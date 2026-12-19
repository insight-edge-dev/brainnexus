import { ArticlesView } from "../../src/components/views/ArticlesView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function ArticlesPage() {
  return <ArticlesView mode={getApiMode()} />;
}
