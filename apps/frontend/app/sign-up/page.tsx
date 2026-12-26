import { SignUpView } from "../../src/components/m45/commercial/SignUpView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <SignUpView mode={getApiMode()} />;
}
