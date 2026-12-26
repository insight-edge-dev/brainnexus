import { ClientReadGate } from "../../src/components/ClientReadGate";
import { ChannelsEntry } from "../../src/components/m45/ClientChannels";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function PlatformsPage() {
  const mode = getApiMode();
  return (
    <ClientReadGate mode={mode}>
      <ChannelsEntry mode={mode} />
    </ClientReadGate>
  );
}
