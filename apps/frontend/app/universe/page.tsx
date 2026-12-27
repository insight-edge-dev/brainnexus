// Mission 45 (RC4 criterion 18): the universe, one level at a time, from every client down to one piece.
import { UniverseView, type Spot } from "../../src/components/m45/UniverseView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";
const one = (v: string | string[] | undefined): string | null => (typeof v === "string" && v ? v : null);

export default async function Page({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const q = await searchParams;
  const at: Spot = { client: one(q.client) ?? one(q.tenant), brand: one(q.brand), channel: one(q.channel) };
  return <UniverseView mode={getApiMode()} at={at} />;
}
