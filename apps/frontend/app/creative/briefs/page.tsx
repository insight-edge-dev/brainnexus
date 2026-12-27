import { ClientReadGate } from "../../../src/components/ClientReadGate";
import { CreativeBriefsView } from "../../../src/components/creative-lab/CreativeBriefsView";
import { getApiMode } from "../../../src/lib/mode";

// Mission 41 Lane C (operator-approved beyond RC4): structured creative briefs.
export const dynamic = "force-dynamic";

export default async function CreativeBriefsPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const sp = await searchParams;
  const brief = typeof sp.brief === "string" && /^bf-[0-9a-f]{16}$/.test(sp.brief) ? sp.brief : null;
  return (
    <ClientReadGate mode={getApiMode()}>
      <CreativeBriefsView mode={getApiMode()} initialBrief={brief} />
    </ClientReadGate>
  );
}
