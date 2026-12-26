import { MyDataView } from "../../src/components/m45/commercial/MyDataView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <MyDataView mode={getApiMode()} />;
}
