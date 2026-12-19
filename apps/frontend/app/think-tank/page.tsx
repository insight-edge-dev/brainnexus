import { ThinkTankView } from "../../src/components/views/ThinkTankView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function ThinkTankPage() {
  return <ThinkTankView mode={getApiMode()} />;
}
