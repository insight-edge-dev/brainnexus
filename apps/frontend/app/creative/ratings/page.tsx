import { RatingsView } from "../../../src/components/m45/RatingsView";
import { getApiMode } from "../../../src/lib/mode";

// Mission 45 (PROPOSED beyond RC4): people rate finished pieces without seeing the score of the quality check.
export const dynamic = "force-dynamic";

export default function CreativeRatingsPage() {
  return <RatingsView mode={getApiMode()} />;
}
