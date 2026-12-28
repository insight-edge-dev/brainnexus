import { SessionView } from "../../src/components/views/SessionView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function SessionPage() {
  return <SessionView mode={getApiMode()} operator={process.env.BN_PLATFORM_OPERATOR_TENANT || "platform-operator"} />;
}
