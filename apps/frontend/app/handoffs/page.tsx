import { HandoffsView } from "../../src/components/views/HandoffsView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function HandoffsPage() {
  return <HandoffsView mode={getApiMode()} />;
}
