import { ClientReadGate } from "../../src/components/ClientReadGate";
import { ArticlesView } from "../../src/components/views/ArticlesView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function ArticlesPage() {
  return (
    <ClientReadGate mode={getApiMode()}>
      <ArticlesView mode={getApiMode()} />
    </ClientReadGate>
  );
}
