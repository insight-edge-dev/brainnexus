// Mission 45 (sandbox, pre-T00): links in posts.
import { LinksView } from "../../../../src/components/m45/GuardianLanes";
import { getApiMode } from "../../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <LinksView mode={getApiMode()} />;
}
