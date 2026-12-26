import { notFound } from "next/navigation";
import { DemoRunsView } from "../../src/components/views/DemoRunsView";
import { sessionOnly } from "../../src/lib/dev-principal";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

/** Demonstration files of a development computer (Mission 45: neither the page nor its menu entry exists on a server). */
export default function DemoPage() {
  if (sessionOnly()) notFound();
  return <DemoRunsView mode={getApiMode()} />;
}
