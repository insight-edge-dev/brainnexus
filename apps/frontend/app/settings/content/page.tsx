// Mission 44 (operator OP-11, beyond RC4; sandbox, pre-T00): what a client may choose about its own presenter and voices.
import { ContentSettingsView } from "../../../src/components/m44/ContentSettingsView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <ContentSettingsView mode={getApiMode()} />;
}
