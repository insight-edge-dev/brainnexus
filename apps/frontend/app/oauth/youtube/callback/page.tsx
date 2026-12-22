import { YouTubeCallbackView } from "../../../../src/components/m39/YouTubeCallbackView";
import { getApiMode } from "../../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <YouTubeCallbackView mode={getApiMode()} />;
}
