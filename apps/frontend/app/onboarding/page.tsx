import { LaunchPage } from "../../src/components/m45/LaunchPage";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function OnboardingPage() {
  return <LaunchPage mode={getApiMode()} />;
}
