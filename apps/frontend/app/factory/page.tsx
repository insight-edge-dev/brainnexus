import { ClientReadGate } from "../../src/components/ClientReadGate";
import { RoleChanges } from "../../src/components/m45/RoleChanges";
import { FactoryView } from "../../src/components/views/FactoryView";
import { getApiMode } from "../../src/lib/mode";

export const dynamic = "force-dynamic";

export default function FactoryPage() {
  return (
    <>
      <ClientReadGate mode={getApiMode()}>
        <FactoryView mode={getApiMode()} />
      </ClientReadGate>
      <RoleChanges mode={getApiMode()} />
    </>
  );
}
