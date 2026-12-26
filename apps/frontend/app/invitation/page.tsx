import { InvitationView } from "../../src/components/views/InvitationView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function InvitationPage() {
  return <InvitationView mode={getApiMode()} />;
}
