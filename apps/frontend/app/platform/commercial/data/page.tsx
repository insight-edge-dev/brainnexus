import { ClientsDataView } from "../../../../src/components/m45/commercial/ClientsDataView";
import { getApiMode } from "../../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <ClientsDataView mode={getApiMode()} />;
}
