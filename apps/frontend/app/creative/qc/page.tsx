import { ClientReadGate } from "../../../src/components/ClientReadGate";
import { CreativeQcView } from "../../../src/components/creative-lab/CreativeQcView";
import { getApiMode } from "../../../src/lib/mode";

// Mission 41 Lane C (operator-approved beyond RC4): QC and output view.
export const dynamic = "force-dynamic";

export default async function CreativeQcPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const sp = await searchParams;
  const report = typeof sp.report === "string" && /^qc-[0-9a-f]{16}$/.test(sp.report) ? sp.report : null;
  return (
    <ClientReadGate mode={getApiMode()}>
      <CreativeQcView mode={getApiMode()} initialReport={report} />
    </ClientReadGate>
  );
}
