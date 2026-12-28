"use client";

/**
 * The frame of a page about one brand (Mission 43, lib/client-read.ts; Mission 45: every such page). A Super Admin has no
 * brand of their own, so below the title they choose the client and the brand; the address and this browser tab keep the
 * choice from page to page. The page is mounted only when there is one, and again when it changes: nothing is shown as
 * empty that was not asked, and data of one client is never left under the name of another. What may be read is decided
 * by the server, which records every read. For everybody else the page is unchanged.
 */
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, type ReactNode } from "react";
import { clientReadOf, type ClientRead } from "../lib/client-read";
import type { ApiMode } from "../lib/mode";
import { clientsApi, type ClientOut } from "../lib/multiclient-client";
import { findNav } from "../lib/nav";
import { ROLE_REQUIREMENTS, roleBlock } from "../lib/roles";
import { useSandbox } from "../lib/use-sandbox";
import { isPlatformAdmin, ScopeBar, useWorkspaceScope } from "./m37/common";
import { useShellStatus } from "./shell/ShellStatus";
import { PageBarProvider } from "./ui/PageBar";
import { EmptyState, LoadingState, Notice, PageHeader } from "./ui/primitives";

const Reading = createContext<ClientRead | null>(null);

/** The client this page is showing to a Super Admin, or null (the signed-in account's own organization). */
export function useClientRead(): ClientRead | null {
  return useContext(Reading);
}

export function ClientReadGate({ mode, children }: { mode: ApiMode; children: ReactNode }) {
  const { context } = useShellStatus();
  const pathname = usePathname() ?? "/";
  const asked = clientReadOf(pathname, useSearchParams());
  if (mode !== "connected-sandbox") return <>{children}</>;
  if (context.status === "loading" || context.status === "idle") return <LoadingState label="Loading…" rows={3} />;
  if (isPlatformAdmin(context.data)) return <Chosen pathname={pathname} asked={asked}>{children}</Chosen>;
  // a link that names a client: the server answers who may read it
  return asked ? <Reading.Provider key={`${asked.tenant_id}/${asked.brand_id}`} value={asked}>{children}</Reading.Provider> : <>{children}</>;
}

function Chosen({ pathname, asked, children }: { pathname: string; asked: ClientRead | null; children: ReactNode }) {
  const scope = useWorkspaceScope("connected-sandbox");
  const router = useRouter();
  const { select, tenantParam, brandId } = scope;
  const { context } = useShellStatus();
  const [tenant, brand] = [asked?.tenant_id ?? null, asked?.brand_id ?? null];
  // The own organization is no client: its brand is remembered, and the page then opens as the account's own.
  const own = !!tenant && !!context.data?.scopes.some((s) => s.tenant_id === tenant);
  // the address leads: a link that names a client is remembered like a choice made here
  useEffect(() => {
    if (!tenant || !brand) return;
    select(tenant, brand);
    if (own) router.replace(pathname, { scroll: false });
  }, [tenant, brand, select, own, pathname, router]);
  useEffect(() => {
    if (tenant || !tenantParam || !brandId) return;
    const q = new URLSearchParams(window.location.search);
    q.set("tenant", tenantParam);
    q.set("brand", brandId);
    router.replace(`${pathname}?${q}`, { scroll: false });
  }, [tenant, tenantParam, brandId, pathname, router]);

  if (own) return <LoadingState label="Loading…" rows={3} />;
  const ownBrand = !asked && scope.settled && !tenantParam && scope.brands.length > 0;
  const bar = (
    <div data-testid="client-read" data-tenant={tenant ?? ""} data-brand={brand ?? ""} style={{ marginBottom: "1rem" }}>
      <ScopeBar scope={scope} testId="client-read-bar" clientOnly={ownBrand} />
      {asked ? (
        <p className="small muted" style={{ margin: "0.35rem 0 0" }}>
          {pathname === "/security" ? "Read-only, except for the record of a change of an access key." : "Read-only: only the client's own team changes these records."}
        </p>
      ) : null}
    </div>
  );
  if (asked)
    return (
      <PageBarProvider value={bar}>
        <Reading.Provider key={`${asked.tenant_id}/${asked.brand_id}`} value={asked}>
          {children}
        </Reading.Provider>
      </PageBarProvider>
    );
  const failed = scope.clientsError ?? scope.client.state.error;
  // an administrator who works for brands of the own organization too: a client can still be chosen
  if (ownBrand) return <PageBarProvider value={bar}>{children}</PageBarProvider>;
  // no list to choose from: the page says the rest
  if (scope.settled && !tenantParam && failed) return <>{children}</>;
  const loading = !scope.settled || !!brandId || (!!tenantParam && !failed && !scope.client.state.data);
  return (
    <PageBarProvider value={bar}>
      <PageHeader title={findNav(pathname)?.entry.label ?? "One brand"} />
      {loading ? (
        <LoadingState label="Loading…" rows={3} />
      ) : failed ? (
        <Notice tone="bad">This client could not be loaded: {failed.message}</Notice>
      ) : tenantParam ? (
        <EmptyState icon="brand" title="This client has no brand yet" testId="client-read-no-brand">
          <Link href={`/platform/clients/${encodeURIComponent(tenantParam)}`}>Add a brand to this client</Link>
        </EmptyState>
      ) : (
        <EmptyState icon="users" title="Choose a client above" testId="client-read-choose">
          This page shows one brand at a time. Your choice stays while you go from page to page.
        </EmptyState>
      )}
      {loading || pathname === "/security" ? null : <PlatformStart />}
    </PageBarProvider>
  );
}

/** Forms and tools that create or change records: not rendered while reading a client. */
export function OwnRecordsOnly({ children }: { children: ReactNode }) {
  return useClientRead() ? null : <>{children}</>;
}

/** What the platform's own people start, and only for a brand of the platform's own organization (Mission 45). */
const STARTS: Record<string, string> = {
  "/continuity": "A continuity check is started only for a brand of the platform's own organization.",
  "/lifecycle": "A check of what runs out is started only for a brand of the platform's own organization.",
  "/security": "For the key of a client's connection, choose the client above. This is about the platform's own organization.",
  "/benchmark": "A simulated comparison is started only for a brand of the platform's own organization.",
};

/**
 * The form of such a start, or the one condition that is still missing and where it is met: a brand of the platform's own
 * organization, a person who may start it, or this page opened for that brand. No permission is given here: the server decides.
 */
export function PlatformStart({ children }: { children?: ReactNode }) {
  const { mode, context, portal } = useShellStatus();
  const reading = useClientRead();
  const what = STARTS[usePathname() ?? ""];
  if (!what) return null;
  if (mode !== "connected-sandbox") return <>{children}</>;
  if ([context.status, portal.status].some((s) => s === "loading" || s === "idle")) return null;
  const team = isPlatformAdmin(context.data) || portal.data?.portal === "super_admin";
  const tenant = context.data?.scopes[0]?.tenant_id;
  if (!team || !tenant) return reading ? null : <>{children}</>;
  return <OwnStart what={what} tenant={tenant} admin={isPlatformAdmin(context.data)} roles={context.data?.roles ?? null} here={!reading && !!children}>{children}</OwnStart>;
}

function OwnStart({ what, tenant, admin, roles, here, children }: { what: string; tenant: string; admin: boolean; roles: readonly string[] | null; here: boolean; children?: ReactNode }) {
  const pathname = usePathname() ?? "";
  const load = useCallback(() => clientsApi.get(tenant), [tenant]);
  const { state } = useSandbox<ClientOut>("connected-sandbox", load);
  const note = (state_: string, body: ReactNode) => (
    <div data-testid="platform-start" data-state={state_}>
      <Notice tone="info">{what} {body}</Notice>
    </div>
  );
  if (state.status === "error") return note("unknown", <>Its brands could not be loaded: {state.error?.message}</>);
  if (!state.data) return null;
  const brand = state.data.brands.find((b) => b.status !== "archived");
  const t = encodeURIComponent(tenant);
  if (!brand)
    return note("no-brand", <>It has no brand yet. {admin ? <Link href={`/platform/clients/${t}`}>Add a brand to the platform&apos;s organization</Link> : "An administrator of the platform adds one."}</>);
  const block = roleBlock(roles, ROLE_REQUIREMENTS.platformStart);
  if (block)
    return note("no-role", <>{block} Another person approves the result. {admin ? <Link href={`/workspace?tenant=${t}&tab=team`}>Invite a person to the platform&apos;s organization</Link> : "An administrator of the platform invites people."}</>);
  if (!here) return note("elsewhere", <Link href={`${pathname}?tenant=${t}&brand=${encodeURIComponent(brand.brand_id)}`}>Open this page for {brand.name}</Link>);
  return <>{children}</>;
}
