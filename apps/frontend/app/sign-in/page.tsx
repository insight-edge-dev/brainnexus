import { SignInView } from "../../src/components/views/SignInView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function SignInPage() {
  return <SignInView mode={getApiMode()} operator={process.env.BN_PLATFORM_OPERATOR_TENANT || "platform-operator"} />;
}
