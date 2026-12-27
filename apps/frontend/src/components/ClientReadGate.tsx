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
import { createContext, useContext, useEffect, type ReactNode } from "react";
import { clientReadOf, type ClientRead } from "../lib/client-read";
import type { ApiMode } from "../lib/mode";
import { findNav } from "../lib/nav";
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
  const [tenant, brand] = [asked?.tenant_id ?? null, asked?.brand_id ?? null];
  // the address leads: a link that names a client is remembered like a choice made here
  useEffect(() => {
    if (tenant && brand) select(tenant, brand);
  }, [tenant, brand, select]);
  useEffect(() => {
    if (tenant || !tenantParam || !brandId) return;
    const q = new URLSearchParams(window.location.search);
    q.set("tenant", tenantParam);
    q.set("brand", brandId);
    router.replace(`${pathname}?${q}`, { scroll: false });
  }, [tenant, tenantParam, brandId, pathname, router]);

  const bar = (
    <div data-testid="client-read" data-tenant={tenant ?? ""} data-brand={brand ?? ""} style={{ marginBottom: "1rem" }}>
      <ScopeBar scope={scope} testId="client-read-bar" />
      {asked ? (
        <p className="small muted" style={{ margin: "0.35rem 0 0" }}>
          Read-only: only the client&apos;s own team changes these records.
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
  // an administrator who works for brands of the own organization too, or no list to choose from: the page says the rest
  if (scope.settled && !tenantParam && (failed || scope.brands.length > 0)) return <>{children}</>;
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
    </PageBarProvider>
  );
}

/** Forms and tools that create or change records: not rendered while reading a client. */
export function OwnRecordsOnly({ children }: { children: ReactNode }) {
  return useClientRead() ? null : <>{children}</>;
}
