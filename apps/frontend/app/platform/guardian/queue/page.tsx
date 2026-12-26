// Mission 45 (sandbox, pre-T00): the queue of every client.
import { QueueListView } from "../../../../src/components/m45/GuardianLanes";
import { getApiMode } from "../../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function Page() {
  return <QueueListView mode={getApiMode()} />;
}
