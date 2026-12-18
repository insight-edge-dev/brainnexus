import { SpendView } from "../../src/components/views/SpendView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function SpendPage() {
  return <SpendView mode={getApiMode()} />;
}
