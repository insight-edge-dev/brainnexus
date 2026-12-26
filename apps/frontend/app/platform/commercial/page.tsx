import { ClientsCreditsView } from "../../../src/components/m45/commercial/ClientsCreditsView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <ClientsCreditsView mode={getApiMode()} />;
}
