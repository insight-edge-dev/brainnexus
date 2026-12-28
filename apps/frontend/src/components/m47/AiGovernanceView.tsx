"use client";

/** Mission 47 (PROPOSED ADR-0080; beyond RC4): what AI agents may decide here, and who allowed it. Nothing on this page grants anything by itself. */
import type { AmendmentState } from "../../contracts/generated";
import { amendmentApi } from "../../lib/amendment-client";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { ConnectedOnly } from "../m37/common";
import { ResourceGate } from "../ui/resource";
import { PageHeader } from "../ui/primitives";
import { Amendment } from "./Amendment";

export function AiGovernanceView({ mode }: { mode: ApiMode }) {
  const header = <PageHeader eyebrow="Platform" title="AI Governance Center" subtitle="What AI agents check and decide here, what stays with a person, and who allowed it." />;
  const res = useSandbox<AmendmentState>(mode, amendmentApi.get);
  if (mode === "offline-demo") return <>{header}<ConnectedOnly what="The AI Governance Center" /></>;
  return (
    <ResourceGate resources={[res]} header={header} loadingLabel="Reading what is allowed…" rows={3}>
      {() => (
        <>
          {header}
          <Amendment d={res.state.data as AmendmentState} onChange={res.refresh} />
        </>
      )}
    </ResourceGate>
  );
}
