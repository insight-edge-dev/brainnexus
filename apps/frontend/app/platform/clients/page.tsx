import { PlatformClientsView } from "../../../src/components/m37/PlatformClientsView";
import { Resellers } from "../../../src/components/m45/Resellers";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return (
    <>
      <PlatformClientsView mode={getApiMode()} />
      <Resellers mode={getApiMode()} />
    </>
  );
}
