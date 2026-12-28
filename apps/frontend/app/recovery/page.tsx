import { ClientReadGate } from "../../src/components/ClientReadGate";
import { RecoveryView } from "../../src/components/views/RecoveryView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

/** `?execution=` and `?brand=` name the run to look at (a link from the run itself); the backend checks both again. */
export default async function RecoveryPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const sp = await searchParams;
  const one = (k: string) => (typeof sp[k] === "string" && /^[A-Za-z0-9_.-]{1,128}$/.test(sp[k]) ? sp[k] : "");
  return (
    <ClientReadGate mode={getApiMode()}>
      <RecoveryView mode={getApiMode()} execution={one("execution")} brandId={one("brand")} />
    </ClientReadGate>
  );
}
