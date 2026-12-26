"use client";

/** /onboarding, connected: the launch of a client from its brands to the request for activation (Mission 45, T16). */
import { useState } from "react";
import type { ApiMode } from "../../lib/mode";
import { roleBlock, ROLE_REQUIREMENTS } from "../../lib/roles";
import { DevPrincipalSwitch } from "../DevPrincipalSwitch";
import { ScopeBar, useWorkspaceScope } from "../m37/common";
import { InvitationsPanel } from "../m39/TeamOnboarding";
import { EmptyState, PageHeader } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { OnboardingView } from "../views/OnboardingView";
import { LaunchBoard } from "./LaunchBoard";
import { PeopleAccess } from "./MemberAccess";

function Header() {
  return <PageHeader eyebrow="Set up" title="Launch a client" subtitle="Brands, their pages and channels, languages, addresses, goals, people. At the end you check everything and ask for activation." />;
}

export function LaunchPage({ mode }: { mode: ApiMode }) {
  return mode === "offline-demo" ? <OnboardingView mode={mode} /> : <Connected mode={mode} />;
}

function Connected({ mode }: { mode: ApiMode }) {
  const scope = useWorkspaceScope(mode);
  const [form, setForm] = useState(false);
  const block = roleBlock(scope.roles, ROLE_REQUIREMENTS.teamAdmin);
  if (scope.ctx.state.status === "ok" && scope.settled && scope.options.length === 0)
    return (
      <>
        <Header />
        <EmptyState title="No client yet" testId="launch-no-client">You do not belong to a client. The platform administrator creates one and invites you.</EmptyState>
      </>
    );
  return (
    <ResourceGate resources={[scope.ctx, scope.client]} header={<Header />} loadingLabel="Loading the client…" rows={3}>
      {() => (
        <>
          <Header />
          <section className="card" aria-label="Client">
            <ScopeBar scope={scope} />
            <div className="card-body"><DevPrincipalSwitch mode={mode} /></div>
          </section>
          {scope.tenantId ? (
            <div className="stack mt-2" key={scope.tenantId}>
              <LaunchBoard mode={mode} scope={scope} />
              {block ? null : (
                <>
                  <PeopleAccess mode={mode} scope={scope} />
                  <InvitationsPanel mode={mode} scope={scope} />
                </>
              )}
              <section className="card card-pad stack" aria-labelledby="w01-h">
                <h2 id="w01-h">Have the brand form checked</h2>
                <p style={{ margin: 0 }}>One long form with everything about a brand. The system checks it, one person approves it, and the answers then appear above as a draft property.</p>
                <div><button type="button" className="btn" aria-expanded={form} data-testid="w01-open" onClick={() => setForm(!form)}>{form ? "Close the form" : "Open the form"}</button></div>
              </section>
              {form ? <OnboardingView mode={mode} /> : null}
            </div>
          ) : null}
        </>
      )}
    </ResourceGate>
  );
}
