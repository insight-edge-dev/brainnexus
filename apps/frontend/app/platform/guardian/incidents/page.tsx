import { IncidentsView } from "../../../../src/components/m45/IncidentsView";
import { getApiMode } from "../../../../src/lib/mode";

export const dynamic = "force-dynamic";

const one = (v: string | string[] | undefined): string | null => (typeof v === "string" && v ? v : null);

/** `?alert=&client=`: opened from an alert. */
export default async function Page({ searchParams }: { searchParams: Promise<{ alert?: string | string[]; client?: string | string[] }> }) {
  const q = await searchParams;
  return <IncidentsView mode={getApiMode()} alert={one(q.alert)} client={one(q.client)} />;
}
