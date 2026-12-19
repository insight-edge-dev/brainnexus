import { ProvidersView } from "../../src/components/views/ProvidersView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function ProvidersPage() {
  return <ProvidersView mode={getApiMode()} />;
}
