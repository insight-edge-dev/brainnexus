import { QualityView } from "../../src/components/m45/QualityView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function QualityPage() {
  return <QualityView mode={getApiMode()} />;
}
