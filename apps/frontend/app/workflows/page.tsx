import { redirect } from "next/navigation";

/** Mission 45: the list of all runs shows the same with a search, filters and further pages. */
export default function WorkflowsPage() {
  redirect("/executions");
}
