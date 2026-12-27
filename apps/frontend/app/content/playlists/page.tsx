import { ClientReadGate } from "../../../src/components/ClientReadGate";
import { PlaylistsView } from "../../../src/components/m45/PlaylistsView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function PlaylistsPage() {
  return (
    <ClientReadGate mode={getApiMode()}>
      <PlaylistsView mode={getApiMode()} />
    </ClientReadGate>
  );
}
