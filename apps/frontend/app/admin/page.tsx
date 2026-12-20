import { AdminView } from "../../src/components/views/AdminView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function AdminPage() {
  return <AdminView mode={getApiMode()} />;
}
