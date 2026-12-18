import Link from "next/link";
import { EmptyState, PageHeader } from "../src/components/ui/primitives";

export default function NotFound() {
  return (
    <>
      <PageHeader title="Page not found" subtitle="This module does not exist or is not built yet." />
      <section className="card">
        <EmptyState icon="search" title="Nothing here" testId="not-found">
          Use the sidebar to open an available module.
        </EmptyState>
        <div className="card-foot">
          <Link href="/">Back to Overview</Link>
        </div>
      </section>
    </>
  );
}
