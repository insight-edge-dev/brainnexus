import { SearchFiguresView } from "../../src/components/m45/SearchFigures";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function SearchFiguresPage() {
  return <SearchFiguresView mode={getApiMode()} />;
}
