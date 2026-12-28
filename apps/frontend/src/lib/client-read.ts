/**
 * A Super Admin opens a page about one brand for a client (Mission 43; Mission 45: every such page of the menu).
 *
 * The page address names the client and the brand (`/media?tenant=…&brand=…`). While it does, the requests of these pages
 * carry both, and the backend decides (core/client_read.py): platform administrators only, reads only, every read recorded.
 * Nothing here grants access: for anybody else the backend answers 403. The address is read when a request is made, so
 * there is no second copy of the scope that could disagree with what the page shows.
 */
export interface ClientRead {
  tenant_id: string;
  brand_id: string;
}

export const CLIENT_READ_PAGES = [
  "/media", "/platforms", "/analytics", "/cockpit", "/calendar", "/intelligence", "/research", "/articles", "/benchmark", "/budget", "/credits", "/usage",
  "/evidence", "/factory", "/handoffs", "/continuity", "/lifecycle", "/creative/briefs", "/creative/qc", "/creative/references", "/creative/ratings",
  "/creative/dna", "/think-tank", "/memory", "/pipeline", "/production", "/recovery", "/studio", "/runs", "/policy", "/security", "/content/playlists",
] as const;
/** The parts of the interface that answer for the named client (`client_scope` in the backend, test_m45_client_pages.py; `content/items`
 * filters by client and brand itself: without them the results on /analytics counted the pieces of every client). `platforms/switches`
 * belongs to the whole installation: the Super Admin names a client in it, and it is never read in a client's place. */
const COVERED =
  /^(brands|channels|creative|media|platforms(?!\/switches)|analytics|cockpit|calendar|intelligence|research|articles|benchmark|credits|usage|evidence|factory|context\/handoffs|continuity|lifecycle|policy|security|content-requests|content\/items|brain\/executions|think-tank|memory|knowledge|pipeline|production|recovery|publishing|registries|conversions|next-steps|channel-growth|result-origins|playlists|platform-rules|seo-diagnostics|journeys|subscriptions|tenancy|monitoring|certification|launch-readiness)(?=[/?]|$)/;
const ID = /^[A-Za-z0-9_.-]{1,128}$/;

export function isClientReadPage(pathname: string | null | undefined): boolean {
  return (CLIENT_READ_PAGES as readonly string[]).includes(pathname ?? "");
}

export function clientReadOf(pathname: string | null | undefined, params: { get(name: string): string | null }): ClientRead | null {
  if (!isClientReadPage(pathname)) return null;
  const tenant = params.get("tenant") ?? "";
  const brand = params.get("brand") ?? "";
  return ID.test(tenant) && ID.test(brand) ? { tenant_id: tenant, brand_id: brand } : null;
}

export function clientReadHref(pathname: string, scope: ClientRead): string {
  return `${pathname}?${new URLSearchParams({ tenant: scope.tenant_id, brand: scope.brand_id })}`;
}

/** The request path with the client the page is about. Writes carry it too, so that the backend refuses them by name. */
export function withClient(path: string, scope: ClientRead | null): string {
  if (!scope || !COVERED.test(path)) return path;
  const [route, query = ""] = path.split("?", 2);
  const q = new URLSearchParams(query);
  q.set("tenant_id", scope.tenant_id);
  q.set("brand_id", scope.brand_id); // the page says which brand it shows, so every request is about that brand
  return `${route}?${q}`;
}

/** `withClient` for the page that is open now. */
export function clientPath(path: string): string {
  if (typeof window === "undefined") return path;
  return withClient(path, clientReadOf(window.location.pathname, new URLSearchParams(window.location.search)));
}
