import { FacebookCallbackView } from "../../../../src/components/channels/FacebookCallbackView";
import { getApiMode } from "../../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <FacebookCallbackView mode={getApiMode()} />;
}
