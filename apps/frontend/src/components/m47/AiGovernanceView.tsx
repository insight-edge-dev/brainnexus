"use client";

/** Mission 47 (PROPOSED ADR-0080; beyond RC4): what AI agents may decide here, and who allowed it. Nothing on this page grants anything by itself. */
import type { AmendmentState, ContextResponse } from "../../contracts/generated";
import { amendmentApi } from "../../lib/amendment-client";
import type { ApiMode } from "../../lib/mode";
import { sandboxApi } from "../../lib/sandbox-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ConnectedOnly, isPlatformAdmin } from "../m37/common";
import { ResourceGate } from "../ui/resource";
import { PageHeader } from "../ui/primitives";
import { AiTeam, ReleaseLooks } from "./AiTeam";
import { Amendment } from "./Amendment";
import { ContentRulesCard } from "./ContentRulesCard";
import { Duties } from "./Duties";
import { LookMoney } from "./LookMoney";

export function AiGovernanceView({ mode }: { mode: ApiMode }) {
  const header = <PageHeader eyebrow="Platform" title="AI Governance Center" subtitle="What AI agents check and decide here, what stays with a person, and who allowed it." />;
  const res = useSandbox<AmendmentState>(mode, amendmentApi.get);
  const me = useSandbox<ContextResponse>(mode, sandboxApi.context).state.data;
  if (mode === "offline-demo") return <>{header}<ConnectedOnly what="The AI Governance Center" /></>;
  return (
    <ResourceGate resources={[res]} header={header} loadingLabel="Reading what is allowed…" rows={3}>
      {() => (
        <>
          {header}
          <div className="stack">
            {isPlatformAdmin(me) ? <><AiTeam mode={mode} /><ContentRulesCard mode={mode} /><ReleaseLooks mode={mode} /><LookMoney mode={mode} /><Duties mode={mode} /></> : null}
            <Amendment d={res.state.data as AmendmentState} onChange={res.refresh} />
          </div>
        </>
      )}
    </ResourceGate>
  );
}
