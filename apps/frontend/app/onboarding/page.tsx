import { OnboardingView } from "../../src/components/views/OnboardingView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function OnboardingPage() {
  return <OnboardingView mode={getApiMode()} />;
}
