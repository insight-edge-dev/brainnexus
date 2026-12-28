"use client";

/**
 * /budget: one read-only view of budget and usage state, assembled only from values the backend returned:
 * GET /sandbox/v1/providers (real execution, approved caps), /spend (real cap, real spend, denied attempts),
 * /usage/controls (W29 real spend cap) and /credits/wallet (W30 synthetic test credits). What was really spent comes from the
 * records of the orders (StoredSpend, Super Admin only); the ledger behind /spend holds practice figures. It is shown exactly as
 * returned (0 is 0); a value the backend did not return is "Unknown", never 0. Synthetic credits are labelled as such
 * and are never money. There is no charge, top-up, raise-cap or enable control.
 */
import Link from "next/link";
import { useCallback, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import type { BrandList, CreditWalletOut, SpendResponse } from "../../contracts/generated";
import { providersApi, type ProvidersResult } from "../../lib/providers-client";
import { sandboxApi } from "../../lib/sandbox-client";
import { usageApi, type UsageControls } from "../../lib/usage-client";
import { pickBrand, useConsoleResource } from "../../lib/use-workflow";
import { formatInt } from "../../lib/format";
import { MOCK_SPEND } from "../../mock/budget";
import { MOCK_PROVIDERS } from "../../mock/providers";
import { MOCK_CREDIT_WALLET, MOCK_USAGE_CONTROLS } from "../../mock/usage";
import { MOCK_WORKFLOW_BRANDS } from "../../mock/workflows";
import { BrandSelect } from "../forms/shared";
import { SyntheticLabel } from "../SyntheticLabel";
import { StoredSpend, StoredSpendKpi, nothingSpent, useStoredSpend } from "../m45/commercial/StoredSpend";
import { Icon } from "../ui/Icon";
import { KpiCard, Notice, PageHeader } from "../ui/primitives";
import { ApiUnavailable, ResourceGate } from "../ui/resource";
import { OfflineSampleNotice } from "../ui/workflow";

const PROVIDERS_SAMPLE: ProvidersResult = { available: true, data: MOCK_PROVIDERS };

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="Insights"
      title="Budget & Usage"
      subtitle="What may be spent, what has been spent and what was refused. This page only reads: it cannot raise a limit or start a payment."
      actions={
        onRefresh ? (
          <button type="button" className="btn btn-sm" onClick={onRefresh}>
            <Icon name="refresh" size={14} /> Refresh
          </button>
        ) : undefined
      }
    />
  );
}

/** A number exactly as returned; null/undefined is Unknown (never 0). */
function Num({ v, testId, unit = "µcr" }: { v: number | null | undefined; testId: string; unit?: string }) {
  if (typeof v !== "number") {
    return (
      <span data-testid={testId} data-state="UNKNOWN">
        Unknown
      </span>
    );
  }
  return (
    <span data-testid={testId} data-state={v === 0 ? "ZERO" : "NONZERO"} data-value={v}>
      {formatInt(v)} {unit}
    </span>
  );
}

export function BudgetView({ mode }: { mode: ApiMode }) {
  const offline = mode === "offline-demo";
  const providers = useConsoleResource<ProvidersResult>(mode, useCallback(() => providersApi.health(), []), PROVIDERS_SAMPLE);
  const spend = useConsoleResource<SpendResponse>(mode, sandboxApi.spend, MOCK_SPEND);
  const controls = useConsoleResource<UsageControls>(mode, usageApi.usageControls, MOCK_USAGE_CONTROLS);
  const brands = useConsoleResource<BrandList>(mode, sandboxApi.brands, MOCK_WORKFLOW_BRANDS);
  const [chosen, setChosen] = useState("");
  const brand = pickBrand(brands.state.data?.items, chosen);
  const loadWallet = useCallback(
    () => (brand ? usageApi.creditWallet(brand) : Promise.resolve<CreditWalletOut | null>(null)),
    [brand],
  );
  const wallet = useConsoleResource<CreditWalletOut | null>(mode, loadWallet, MOCK_CREDIT_WALLET);
  const stored = useStoredSpend(mode);
  const all = [providers, spend, controls, brands];
  const refresh = () => {
    for (const r of [...all, wallet, stored]) r.refresh();
  };
  return (
    <ResourceGate resources={all} header={<Header />} loadingLabel="Loading budget and usage state…" kpis={4} rows={1}>
      {() => {
        const pr = providers.state.data as ProvidersResult;
        const s = spend.state.data as SpendResponse;
        const c = controls.state.data as UsageControls;
        const w = wallet.state.data;
        const realRows = s.providers.filter((p) => p.kind === "real");
        const realSpend = realRows.length ? realRows.reduce((n, p) => n + p.consumed_microcredits, 0) : null;
        const realExec = pr.available ? pr.data.real_execution ?? "UNKNOWN" : "UNKNOWN";
        const realProviders = pr.available ? pr.data.items.filter((p) => p.kind === "real") : [];
        const nonZeroRealCap = realProviders.filter((p) => typeof p.approved_cap_microcredits === "number" && p.approved_cap_microcredits !== 0);
        return (
          <>
            <Header onRefresh={offline ? undefined : refresh} />
            <div className="stack" data-testid="budget">
              {offline && <OfflineSampleNotice what="budget and usage values" />}
              <div className="grid grid-kpi">
                <KpiCard label="Real execution" value={<span data-testid="budget-real-execution" data-state={realExec}>{realExec}</span>} note="As the server reports it" icon="lock" tone={realExec === "DISABLED" ? "green" : "red"} />
                <KpiCard label="Real calls in the practice ledger" value={<Num v={s.real_cap_microcredits} testId="budget-real-cap" />} note={<>Limit in the use of AI: <Num v={c.real_spend_cap_microcredits} testId="budget-usage-cap" /></>} icon="shield" tone="amber" />
                {offline ? (
                  <KpiCard label="Real spend" value={<Num v={realSpend} testId="budget-real-spend" />} note={`${realRows.length} real provider row(s) in the spend ledger`} icon="spend" />
                ) : (
                  <StoredSpendKpi s={stored} label="Really spent" testId="budget-real-spend" />
                )}
                <KpiCard label="Denied attempts" value={<span data-testid="budget-denied">{formatInt(s.denied_attempts)}</span>} note="Calls the server refused" icon="ban" tone="red" />
              </div>
              {nonZeroRealCap.length > 0 ? (
                <Notice tone="bad">
                  The server reports an approved limit above zero for {nonZeroRealCap.map((p) => p.provider_id).join(", ")}. It cannot be changed here; an administrator of the server checks the settings.
                </Notice>
              ) : (
                <Notice tone="ok" icon="check">
                  <span data-testid="budget-practice">
                    The limits on this page belong to the practice ledger: its limit for real calls is 0, and simulated use is counted in test credits and never billed. Real orders have limits of their own: see{" "}
                    <Link href="/spending">What is allowed</Link>. {nothingSpent(stored) ? "No real spending is recorded." : null}
                  </span>
                </Notice>
              )}
              {offline ? null : <StoredSpend s={stored} />}
              {!pr.available && <ApiUnavailable what="Provider readiness" reason={pr.reason} contract="GET /sandbox/v1/providers" testId="budget-providers-unavailable" />}
              <section className="card" data-testid="budget-synthetic">
                <div className="card-head">
                  <div>
                    <h2>
                      Simulated use <SyntheticLabel />
                    </h2>
                    <p>Use of simulated services and test credits. It is not money and proves nothing about real costs.</p>
                  </div>
                </div>
                <div className="card-body stack">
                  <dl className="kv">
                    <dt>Mock reserved</dt>
                    <dd>
                      <Num v={s.reserved_microcredits} testId="budget-mock-reserved" />
                    </dd>
                    <dt>Mock settled</dt>
                    <dd>
                      <Num v={s.settled_microcredits} testId="budget-mock-settled" />
                    </dd>
                  </dl>
                  <BrandSelect id="budget-brand" brands={brands.state.data?.items ?? []} value={brand} onChange={setChosen} />
                  {wallet.state.status === "error" && wallet.state.error ? (
                    <Notice tone="bad">Synthetic credit wallet could not be loaded: {wallet.state.error.message} ({wallet.state.error.error_code}).</Notice>
                  ) : w === null || w === undefined ? (
                    <p className="muted" data-testid="budget-wallet-none">
                      {wallet.state.status === "loading" ? "Loading the test credits…" : "Choose a brand to see its test credits."}
                    </p>
                  ) : w.wallet_of === "client" ? (
                    <p className="muted" data-testid="budget-wallet-client">
                      This client has credits of its own, not test credits: see <Link href="/credits">Credits</Link>.
                    </p>
                  ) : !w.wallet_exists ? (
                    <p className="muted" data-testid="budget-wallet-none">This brand has no test credits yet.</p>
                  ) : (
                    <dl className="kv" data-testid="budget-wallet">
                      <dt>Granted (test)</dt>
                      <dd>
                        <Num v={w.granted_microcredits} testId="budget-wallet-granted" />
                      </dd>
                      <dt>Available (test)</dt>
                      <dd>
                        <Num v={w.available_microcredits} testId="budget-wallet-available" />
                      </dd>
                      <dt>Reserved (test)</dt>
                      <dd>
                        <Num v={w.reserved_microcredits} testId="budget-wallet-reserved" />
                      </dd>
                      <dt>Consumed (test)</dt>
                      <dd>
                        <Num v={w.consumed_microcredits} testId="budget-wallet-consumed" />
                      </dd>
                      <dt>Billed</dt>
                      <dd data-testid="budget-wallet-billed">{w.billed === false ? "No" : "Unknown"}</dd>
                    </dl>
                  )}
                </div>
              </section>
              <p className="muted" data-testid="budget-links">
                Details: <Link href="/spend">Spend &amp; Usage</Link> · <Link href="/usage">Usage</Link> · <Link href="/credits">Credits</Link> ·{" "}
                <Link href="/providers">Provider Readiness</Link>.
              </p>
            </div>
          </>
        );
      }}
    </ResourceGate>
  );
}
