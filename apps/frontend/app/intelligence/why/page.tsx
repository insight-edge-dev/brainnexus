// Mission 41 Lane D (operator-approved beyond RC4; sandbox, pre-T00).
import { WhyThisTopicView } from "../../../src/components/m41ld/WhyThisTopicView";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <WhyThisTopicView mode={getApiMode()} />;
}
