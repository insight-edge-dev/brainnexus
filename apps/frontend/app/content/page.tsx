import { ContentCenterView } from "../../src/components/m41/ContentCenterView";
import { viewFrom, viewQuery } from "../../src/lib/content-view";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

/** The view and its filters come from the address (lib/content-view.ts); the backend validates every value again. */
export default async function ContentPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const initial = viewFrom(await searchParams);
  // A new filter set from a link remounts the list with that selection.
  return <ContentCenterView key={viewQuery(initial)} mode={getApiMode()} initial={initial} />;
}
