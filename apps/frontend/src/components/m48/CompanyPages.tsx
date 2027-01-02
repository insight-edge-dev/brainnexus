"use client";

/**
 * /intelligence/company and its twenty screens (Mission 48, PROPOSED ADR-0089, beyond RC4): one research about one company, inside the Intelligence area.
 * This file is the frame: whose research, which screen, and what is switched off here. The server decides what may be read and done.
 */
import Link from "next/link";
import { useCallback, useMemo, type ComponentType } from "react";
import type { CiStatus } from "../../contracts/generated";
import { GROUPS, SCREENS, companyApi, pathOf, screenOf, sentence, type Screen } from "../../lib/company-client";
import type { ApiMode } from "../../lib/mode";
import { pollMs, usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { ConnectedOnly, ScopeBar, useWorkspaceScope } from "../m37/common";
import { SectionGate } from "../m41/common";
import { NoBrandInScope } from "../m41ld/common";
import { useShellStatus } from "../shell/ShellStatus";
import { Notice, PageHeader } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { Backfill, Coverage, Freshness, Progress } from "./Reading";
import { AskKnowledge, Library, Review, StatementsPage } from "./Knowledge";
import { Competitors, Planning, Timeline, Topics } from "./Insight";
import { History, Overview } from "./Overview";
import { Budgets, Configuration, Range, Schedule } from "./Setup";
import { Discovery, Registry } from "./Sources";
import type { Ctx } from "./parts";
import "./company.css";

const VIEW: Record<string, ComponentType<{ c: Ctx }>> = {
  overview: Overview, configuration: Configuration, range: Range, discovery: Discovery, sources: Registry, backfill: Backfill, progress: Progress, library: Library, review: Review, facts: StatementsPage,
  timeline: Timeline, competitors: Competitors, topics: Topics, ask: AskKnowledge, schedule: Schedule, budgets: Budgets, coverage: Coverage, freshness: Freshness, history: History, planning: Planning,
};

/** Two rows: the parts of the research, and the screens of the open part. */
function Ways({ open }: { open: Screen }) {
  const here = SCREENS.filter((x) => x.group === open.group);
  return (
    <div className="co-nav">
      <nav className="segments" aria-label="Parts of the research" data-testid="company-groups">
        {GROUPS.map((g) => {
          const first = SCREENS.find((x) => x.group === g)!;
          return <Link key={g} href={pathOf(first.id)} data-open={g === open.group}>{g}{g === open.group ? <span className="sr-only"> (open)</span> : null}</Link>;
        })}
      </nav>
      <nav className="page-tabs" aria-label={`Screens: ${open.group}`} data-testid="company-screens">
        {here.map((x) => <Link key={x.id} href={pathOf(x.id)} aria-current={x.id === open.id ? "page" : undefined}>{x.short}</Link>)}
      </nav>
    </div>
  );
}

export function CompanyPage({ mode, screen }: { mode: ApiMode; screen: string }) {
  const scope = useWorkspaceScope(mode);
  const s = screenOf(screen)!;
  const header = <PageHeader eyebrow="Intelligence · Company research" title={s.name} subtitle={s.text} />;
  if (mode === "offline-demo") return <>{header}<ConnectedOnly what="The research about the company" /></>;
  return (
    <ResourceGate resources={[scope.ctx]} header={header} loadingLabel="Loading…" rows={1}>
      {() => (
        <>
          {header}
          <Ways open={s} />
          <ScopeBar scope={scope} testId="company-scope" />
          {scope.brandId && scope.tenantId
            ? <Frame key={`${scope.tenantId}|${scope.brandId}`} mode={mode} tenant={scope.tenantId} brand={scope.brandId} every={pollMs(scope.admin)} screen={s} />
            : <NoBrandInScope scope={scope} testId="company-no-brand" />}
        </>
      )}
    </ResourceGate>
  );
}

function Frame({ mode, tenant, brand, every, screen }: { mode: ApiMode; tenant: string; brand: string; every: number; screen: Screen }) {
  const portal = useShellStatus().portal.data;
  const api = useMemo(() => companyApi(tenant, brand), [tenant, brand]);
  const s = useSandbox<CiStatus>(mode, useCallback(() => api.status(), [api]));
  // the figures move only while something is read
  usePoll(s.poll, every, !!s.state.data?.work_open);
  const View = VIEW[screen.id];
  return (
    <SectionGate state={s.state} retry={s.retry} what="The research" testId="company-state">
      {(status) => (
        <div className="stack co-frame" data-testid={`company-${screen.id}`}>
          <Switches s={status} />
          {!status.profile && screen.id !== "configuration" && screen.id !== "range" && screen.id !== "history" ? (
            <Notice>
              <span data-testid="company-no-profile">Nothing is set up for this brand yet. <Link href={pathOf("configuration")}>Describe the company first</Link>, then approve sources and read the history.</span>
            </Notice>
          ) : null}
          <View c={{ api, mode, tenant, brand, status, refresh: s.refresh, every, looksOnly: portal?.portal === "client" && portal.client_role === "client_viewer" }} />
        </div>
      )}
    </SectionGate>
  );
}

/** What is off here is said on every screen, because nothing new arrives while it is off. */
function Switches({ s }: { s: CiStatus }) {
  if (s.collecting && s.way_out.open && s.profile_status !== "paused" && s.profile_status !== "archived") return null;
  return (
    <div className="stack" style={{ gap: "0.5rem" }}>
      {s.collecting ? null : <Notice tone="warn"><span data-testid="company-off"><strong>Collection is switched off on this installation.</strong> Work can be prepared, but no page is read until the operator switches it on.</span></Notice>}
      {s.way_out.open ? null : <Notice tone="warn"><span data-testid="company-no-way"><strong>Reading websites is not approved here yet.</strong> {sentence(s.way_out.why ?? "Two administrators record it")}</span></Notice>}
      {s.profile_status === "paused" || s.profile_status === "archived" ? <Notice tone="warn"><span data-testid="company-paused"><strong>The research of this company is {s.profile_status}.</strong> No new work starts. <Link href={pathOf("schedule")}>Change it in the schedule</Link></span></Notice> : null}
    </div>
  );
}
