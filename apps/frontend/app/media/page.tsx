import { ClientReadGate } from "../../src/components/ClientReadGate";
import { MediaView } from "../../src/components/views/MediaView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function MediaPage() {
  const mode = getApiMode();
  return (
    <ClientReadGate mode={mode}>
      <MediaView mode={mode} />
    </ClientReadGate>
  );
}
