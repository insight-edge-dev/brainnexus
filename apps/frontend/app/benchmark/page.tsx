import { ClientReadGate } from "../../src/components/ClientReadGate";
import { BenchmarkView } from "../../src/components/m41le/BenchmarkView";
import { getApiMode } from "../../src/lib/mode";

// Mission 41 Lane E (operator-approved beyond RC4): the real-provider benchmark (mock runs from the console only).
export const dynamic = "force-dynamic";

export default function BenchmarkPage() {
  return (
    <ClientReadGate mode={getApiMode()}>
      <BenchmarkView mode={getApiMode()} />
    </ClientReadGate>
  );
}
