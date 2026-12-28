"use client";

/**
 * Which client, which brand and which days a page is about (Mission 45). The choice is kept while a person goes from page
 * to page (lib/view-choice). It only narrows the question; the server decides what the account may read.
 */
import { useCallback } from "react";
import type { ApiMode } from "../../lib/mode";
import { clientsApi, platformApi } from "../../lib/multiclient-client";
import { sandboxApi } from "../../lib/sandbox-client";
import { useSandbox } from "../../lib/use-sandbox";
import { PERIOD_DAYS, useChosen, usePeriod, type Chosen, type PeriodDays } from "../../lib/view-choice";
import { rememberScope } from "../m37/common";
import { useShellStatus } from "../shell/ShellStatus";
import { Segments } from "../ui/surface";

type Named = { id: string; name: string };
const loadClients = async (): Promise<Named[]> => {
  const all: Named[] = [];
  for (let offset = 0; ; offset += 100) {
    const page = await platformApi.clients({ limit: 100, offset });
    all.push(...page.items.map((c) => ({ id: c.tenant_id, name: c.display_name ?? c.name })));
    if (page.items.length < 100 || offset >= 900) return all;
  }
};

export function ScopeBar({ mode, admin, period = true, brand: withBrand = true }: { mode: ApiMode; admin: boolean; period?: boolean; brand?: boolean }) {
  const [chosen, choose] = useChosen();
  // a client picked here is also the one the pages about one brand open on; "All clients" leaves their choice as it was
  const pick = (next: Partial<Chosen>) => {
    choose(next);
    if (admin && next.tenant) rememberScope(next.tenant, next.brand ?? null);
  };
  const [days, setDays] = usePeriod();
  // an account of one brand has nothing to choose, and one that only reads is not given the list
  const me = useShellStatus().portal.data;
  const noChoice = !withBrand || (!admin && (!!me?.brand_id || me?.client_role === "client_viewer"));
  const tenant = admin ? chosen.tenant : null;
  const clients = useSandbox<Named[]>(mode, useCallback(() => (admin ? loadClients() : Promise.resolve([])), [admin]));
  const brands = useSandbox<Named[]>(mode, useCallback(async () => {
    if (noChoice || (admin && !tenant)) return [];
    return tenant
      ? (await clientsApi.get(tenant)).brands.map((b) => ({ id: b.brand_id, name: b.name }))
      : (await sandboxApi.brands()).items.map((b) => ({ id: b.brand_id, name: b.name }));
  }, [admin, tenant, noChoice]));
  const c = clients.state.data ?? [], b = brands.state.data ?? [];
  // a chosen client that is not in the list (yet) keeps its name, so the choice never looks like "all"
  const own = (list: Named[], id: string | null, name: string | null) => (id && !list.some((x) => x.id === id) ? [{ id, name: name ?? id }, ...list] : list);
  return (
    <div className="scope-bar" data-testid="scope-bar">
      {admin ? (
        <label>
          <span className="sr-only">Client</span>
          <select value={tenant ?? ""} data-testid="scope-client" onChange={(e) => pick({ tenant: e.target.value || null, client: c.find((x) => x.id === e.target.value)?.name ?? null })}>
            <option value="">All clients</option>
            {own(c, tenant, chosen.client).map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
          </select>
        </label>
      ) : null}
      {withBrand && (admin ? !!tenant : b.length > 1) ? (
        <label>
          <span className="sr-only">Brand</span>
          <select value={chosen.brand ?? ""} data-testid="scope-brand" onChange={(e) => pick({ tenant, client: chosen.client, brand: e.target.value || null, brandName: b.find((x) => x.id === e.target.value)?.name ?? null })}>
            <option value="">All brands</option>
            {own(b, chosen.brand, chosen.brandName).map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
          </select>
        </label>
      ) : null}
      {period ? (
        <Segments<`${PeriodDays}`> label="Period" value={`${days}`} testId="scope-days" onChange={(v) => setDays(Number(v) as PeriodDays)}
          options={PERIOD_DAYS.map((d) => ({ id: `${d}` as const, label: `${d}D`, title: d === 1 ? "The last 24 hours" : `The last ${d} days` }))} />
      ) : null}
      {clients.state.status === "error" || brands.state.status === "error" ? <span className="small muted" role="status">The list to choose from could not be read.</span> : null}
    </div>
  );
}
