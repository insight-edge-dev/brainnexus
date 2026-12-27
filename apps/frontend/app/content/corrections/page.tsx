import { CorrectionsView } from "../../../src/components/m45/Corrections";
import { getApiMode } from "../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function CorrectionsPage() {
  return <CorrectionsView mode={getApiMode()} />;
}
