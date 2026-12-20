import { MemoryView } from "../../src/components/views/MemoryView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function MemoryPage() {
  return <MemoryView mode={getApiMode()} />;
}
