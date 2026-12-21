import { PlatformClientsView } from "../../../src/components/m37/PlatformClientsView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <PlatformClientsView mode={getApiMode()} />;
}
