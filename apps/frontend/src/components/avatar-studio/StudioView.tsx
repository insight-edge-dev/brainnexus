"use client";

/**
 * Avatar & Voice Studio (Mission 44, operator-approved, beyond RC4; sandbox, pre-T00) for both dashboards: presenters and
 * voices from the providers' own lists, who is used and why, rights, cost. The Super Admin chooses the client at the top;
 * everybody else sees their own client. The backend decides on every request what may be seen and changed.
 */
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import type { StudioPerson } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { useClientAudience } from "../../lib/use-audience";
import { SECTIONS, type SectionKey } from "../../lib/studio-client";
import { ConnectionError } from "../ConnectionError";
import { ActionStatus, ConnectedOnly, ScopeBar, useWorkspaceScope } from "../m37/common";
import { EmptyState, LoadingState, PageHeader } from "../ui/primitives";
import { CollectionDialog, CollectionsSection } from "./Collections";
import { deskOf } from "./desk";
import { EnginesSection } from "./Engines";
import { ListsSection } from "./Lists";
import type { Desk } from "./parts";
import { PeopleBrowser } from "./PeopleBrowser";
import { PlanSection } from "./Plan";
import { PreferencesSection, type PrefLevel } from "./Preferences";
import { RightsSection } from "./Rights";
import { VoiceLibrarySection } from "./VoiceLibrary";

function People({ desk, kind }: { desk: Desk; kind: "avatar" | "voice" }) {
  const [add, setAdd] = useState<StudioPerson[] | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [turn, setTurn] = useState(0);
  return (
    <section className="card" aria-label={kind === "avatar" ? "Presenters" : "Voices"}>
      <div className="card-head">
        <h2>{kind === "avatar" ? "Presenters" : "Voices"}</h2>
      </div>
      <div className="card-body stack">
        <ActionStatus a={{ done, error: null }} testId="people" />
        <PeopleBrowser key={turn} desk={desk} kind={kind} onAddMany={desk.admin ? setAdd : undefined} />
      </div>
      {add ? <CollectionDialog desk={desk} add={add} onClose={() => setAdd(null)} onSaved={(m) => (setAdd(null), setDone(m), setTurn((n) => n + 1))} /> : null}
    </section>
  );
}

const LEVELS: readonly string[] = ["platform", "client", "brand", "channel", "automation"];

export function AvatarStudioView({ mode, section }: { mode: ApiMode; section: SectionKey }) {
  const scope = useWorkspaceScope(mode);
  const q = useSearchParams();
  const client = useClientAudience();
  const head = <PageHeader eyebrow={scope.admin ? "Super Admin" : "Content"} title="Avatar & Voice Studio" subtitle="Who appears and speaks in your content: look, listen, choose, and see the cost before anything is made." />;
  if (mode === "offline-demo")
    return (
      <>
        {head}
        <ConnectedOnly what="The Avatar & Voice Studio" />
      </>
    );
  const ctx = scope.ctx.state;
  const desk = deskOf(mode, scope);
  const tabs = SECTIONS.filter((s) => (!("admin" in s && s.admin) || desk.admin) && !(s.key === "engines" && desk.viewer));
  const now = tabs.some((s) => s.key === section);
  const query = scope.admin && scope.tenantId ? `?tenant=${encodeURIComponent(scope.tenantId)}${scope.brandId ? `&brand=${encodeURIComponent(scope.brandId)}` : ""}` : "";
  // Once the brands are known; a client without brands still sees its people, collections and rights.
  const ready = scope.settled && (scope.client.state.status === "ok" || scope.client.state.status === "error");
  const level = q?.get("level") ?? "";
  const platformOnly = section === "lists" || section === "voice-library";
  // The Super Admin's own organization is no client: only what counts for everyone can be shown without one.
  const needsClient = scope.admin && !scope.tenantParam && (section === "presenters" || section === "voices" || section === "plan" || section === "rights");
  const key = `${desk.at.tenant ?? scope.tenantId}|${desk.at.brand}`;
  return (
    <>
      {head}
      <nav className="tabs as-tabs" aria-label="Studio sections" data-testid="studio-tabs">
        {tabs.map((s) => (
          <Link key={s.key} className="tab" href={`/avatar-studio/${s.key}${query}`} aria-current={s.key === section ? "page" : undefined}>
            {client && s.key === "engines" ? "Budget" : s.label}
          </Link>
        ))}
      </nav>
      {ctx.status === "error" && ctx.error ? <ConnectionError error={ctx.error} onRetry={scope.ctx.retry} /> : null}
      {ctx.status === "ok" && !platformOnly ? (
        <section className="card as-scope" aria-label="Client and brand">
          <ScopeBar scope={scope} />
        </section>
      ) : null}
      {ctx.status === "error" ? null : !ready ? (
        <LoadingState label="Loading the studio…" rows={2} />
      ) : !now ? (
        <EmptyState icon="lock" title="This part belongs to the Super Admin" testId="studio-not-yours">
          Provider lists and the Voice Library are kept by the platform. Presenters and voices opened to your client are under the other tabs.
        </EmptyState>
      ) : !scope.tenantId ? (
        <EmptyState icon="users" title="No client to show">{scope.admin ? "Create a client first." : "Your account has no client membership."}</EmptyState>
      ) : needsClient ? (
        <section className="card">
          <EmptyState icon="users" title="Choose a client above" testId="studio-choose-client">
            Who can be chosen, what it costs and which rights exist is answered for one client. Preferences for the whole platform, collections and provider lists do not need one.
          </EmptyState>
        </section>
      ) : (
        <div key={platformOnly ? "platform" : key} data-testid={`studio-${section}`}>
          {section === "presenters" ? <People desk={desk} kind="avatar" /> : null}
          {section === "voices" ? <People desk={desk} kind="voice" /> : null}
          {section === "preferences" ? <PreferencesSection desk={desk} tenantName={scope.client.state.data?.display_name || scope.tenantId} start={scope.admin && !scope.tenantParam ? { level: "platform", id: null } : LEVELS.includes(level) ? { level: level as PrefLevel, id: q?.get("id") ?? null } : undefined} /> : null}
          {section === "plan" ? <PlanSection desk={desk} start={{ topic: (q?.get("topic") ?? "").slice(0, 200), piece: q?.get("make") ?? "" }} /> : null}
          {section === "rights" ? <RightsSection desk={desk} brands={scope.brands.map((b) => ({ brand_id: b.brand_id, name: b.name }))} /> : null}
          {section === "collections" ? <CollectionsSection desk={desk} /> : null}
          {section === "engines" ? <EnginesSection desk={desk} /> : null}
          {section === "lists" ? <ListsSection desk={desk} /> : null}
          {section === "voice-library" ? <VoiceLibrarySection desk={desk} /> : null}
        </div>
      )}
    </>
  );
}
