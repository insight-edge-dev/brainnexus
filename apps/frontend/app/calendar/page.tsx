import { CalendarView } from "../../src/components/views/CalendarView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function CalendarPage() {
  return <CalendarView mode={getApiMode()} />;
}
