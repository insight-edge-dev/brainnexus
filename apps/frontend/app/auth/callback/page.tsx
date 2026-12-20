import { AuthCallbackView } from "../../../src/components/views/AuthCallbackView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function AuthCallbackPage() {
  return <AuthCallbackView mode={getApiMode()} />;
}
