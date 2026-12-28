"use client";

import Link from "next/link";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import type { ApiMode } from "../../lib/mode";
import type {
  BrandList,
  CreditLedgerOut,
  CreditPriceBookOut,
  CreditPriceEntryOut,
  CreditReconciliationOut,
  CreditRunList,
  CreditRunResult,
  CreditWalletOut,
} from "../../contracts/generated";
import { MOCK_WORKFLOW_BRANDS } from "../../mock/workflows";
import { MOCK_CREDIT_LEDGER, MOCK_CREDIT_PRICE_BOOK, MOCK_CREDIT_RECONCILIATION, MOCK_CREDIT_RUNS, MOCK_CREDIT_WALLET } from "../../mock/usage";
import { sandboxApi } from "../../lib/sandbox-client";
import { usageApi, type CreditReservationRow } from "../../lib/usage-client";
import { useRetryAll, type SandboxErrorInfo, type SandboxState } from "../../lib/use-sandbox";
import { pickBrand, useConsoleResource } from "../../lib/use-workflow";
import { setOpenBrand } from "../../lib/open-brand";
import { portalKind } from "../../lib/portal";
import { ROLE_REQUIREMENTS, roleBlock } from "../../lib/roles";
import { formatInt, formatUtc, humanize, shortId } from "../../lib/format";
import { OwnRecordsOnly } from "../ClientReadGate";
import { ConnectionError } from "../ConnectionError";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, LoadingState, Notice, PageHeader } from "../ui/primitives";
import { ItemList, OfflineSampleNotice, RunCard } from "../ui/workflow";
import { BrandSelect, useActor, useActorRoles } from "../forms/shared";
import { ClientLedger } from "../m45/commercial/ClientLedger";
import { RealFigures } from "../m45/commercial/RealFigures";
import { useShellStatus } from "../shell/ShellStatus";
import { CreditRunForm } from "./UsageForms";
import { Opt } from "./UsageView";

/** Synthetic test credits (microcredits), never money: no currency symbol, explicit unit. */
function Credits({ value }: { value: number | null | undefined }) {
  if (value === null || value === undefined) return null;
  return <span data-testid="credit-amount">{formatInt(value)} µcr</span>;
}

/** A signed ledger delta; zero is a real recorded zero here (an integer column, never an unknown). */
function Delta({ value }: { value: number }) {
  const s = value > 0 ? `+${formatInt(value)}` : value < 0 ? `−${formatInt(-value)}` : "0";
  return <span>{s}</span>;
}

function Header({ onRefresh, client = false }: { onRefresh?: () => void; client?: boolean }) {
  return (
    <PageHeader
      eyebrow="Insights"
      title="Credit Ledger"
      subtitle={
        client
          ? "The credits of the client: what is free, what the work of a brand holds, and what the records say about it. Nothing is billed here."
          : "The test credits of a brand: balance, what was reserved and used, and the price list behind it. Test credits are not money, and nothing is billed here."
      }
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

/** Loader used before a brand is in scope; never rendered (the view returns early without a brand). */
function noBrand<T>(): Promise<T> {
  return Promise.reject(new Error("no brand in scope"));
}

function isForbidden(e: SandboxErrorInfo | null): boolean {
  return !!e && e.status === 403;
}

function Wallet({ w }: { w: CreditWalletOut }) {
  return (
    <section className="card" data-testid="w30-wallet" data-exists={String(w.wallet_exists)}>
      <div className="card-head">
        <div>
          <h2>
            Synthetic test-credit wallet <SyntheticLabel />
          </h2>
          <p>Credits for tests. Not money, not a balance anyone can spend, withdraw or top up.</p>
        </div>
      </div>
      <div className="card-body stack">
        {!w.wallet_exists ? (
          <p className="muted" data-testid="w30-no-wallet">
            No synthetic wallet exists for this brand (a founder opens one with test credits in the form below).
          </p>
        ) : (
          <dl className="kv" data-testid="w30-balances">
            <Opt label="Granted (synthetic)" value={<Credits value={w.granted_microcredits} />} />
            <Opt label="Available (synthetic)" value={<Credits value={w.available_microcredits} />} />
            <Opt label="Reserved (synthetic)" value={<Credits value={w.reserved_microcredits} />} />
            <Opt label="Consumed (synthetic)" value={<Credits value={w.consumed_microcredits} />} />
            <Opt label="Open reservations" value={w.open_reservations} />
            <Opt label="Opened" value={w.created_at ? formatUtc(w.created_at) : null} />
          </dl>
        )}
      </div>
    </section>
  );
}

function Reconciliation({ r }: { r: CreditReconciliationOut }) {
  const ok = r.state === "BALANCED";
  return (
    <section className="card" data-testid="w30-reconciliation" data-state={r.state}>
      <div className="card-head">
        <div>
          <h2>Reconciliation</h2>
          <p>Ledger entries must sum to the wallet balance. A discrepancy is reported for a human; it is never auto-fixed.</p>
        </div>
        <span className={`pill ${ok ? "ok" : r.state === "NO_WALLET" ? "" : "bad"}`} data-testid="w30-reconciliation-state">
          {humanize(r.state)}
        </span>
      </div>
      <div className="card-body stack">
        <dl className="kv">
          <dt>Entries</dt>
          <dd>{r.entry_count}</dd>
          {Object.entries(r.sums).map(([k, v]) => (
            <Opt key={k} label={`Sum of ${humanize(k).toLowerCase()}`} value={<Credits value={v} />} />
          ))}
          <dt>Auto-fixed</dt>
          <dd>{r.auto_fixed ? "yes" : "no"}</dd>
        </dl>
        <ItemList
          testId="w30-discrepancies"
          none="No discrepancy."
          items={r.discrepancies.map((d) => `${humanize(d.field)}: ledger ${d.ledger_sum ?? "n/a"} · balance ${d.balance ?? "n/a"} (open, not fixed)`)}
        />
      </div>
    </section>
  );
}

function LedgerHistory({ l }: { l: CreditLedgerOut }) {
  const res = (l.reservations ?? []) as CreditReservationRow[];
  return (
    <>
      <section className="card" data-testid="w30-ledger">
        <div className="card-head">
          <div>
            <h2>Ledger history</h2>
            <p>Every movement, oldest first: given, set aside, used, given back. Nothing is changed afterwards.</p>
          </div>
        </div>
        {l.items.length === 0 ? (
          <div className="card-body">
            <p className="muted">No ledger entry for this brand.</p>
          </div>
        ) : (
          <div className="table-wrap">
            <table>
              <caption>Movements of test credits (µcr = a millionth of a credit, not money)</caption>
              <thead>
                <tr>
                  <th scope="col">Recorded</th>
                  <th scope="col">Kind</th>
                  <th scope="col" className="num">Granted</th>
                  <th scope="col" className="num">Available</th>
                  <th scope="col" className="num">Reserved</th>
                  <th scope="col" className="num">Consumed</th>
                  <th scope="col">Reason</th>
                  <th scope="col">Reservation</th>
                  <th scope="col">Actor</th>
                </tr>
              </thead>
              <tbody>
                {l.items.map((e) => (
                  <tr key={e.transaction_id} data-testid="w30-entry" data-kind={e.kind}>
                    <td>{e.created_at ? formatUtc(e.created_at) : null}</td>
                    <th scope="row">
                      {humanize(e.kind)} <SyntheticLabel />
                    </th>
                    <td className="num"><Delta value={e.granted_delta} /></td>
                    <td className="num"><Delta value={e.available_delta} /></td>
                    <td className="num"><Delta value={e.reserved_delta} /></td>
                    <td className="num"><Delta value={e.consumed_delta} /></td>
                    <td>{e.reason}</td>
                    <td>{e.reservation_id ? <code title={e.reservation_id}>{shortId(e.reservation_id)}</code> : null}</td>
                    <td>{e.actor_id}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      <section className="card" data-testid="w30-reservations">
        <div className="card-head">
          <div>
            <h2>Reservations, settlements and releases</h2>
            <p>A settlement never exceeds its reservation; a declined or cancelled charge is released and not counted.</p>
          </div>
        </div>
        {res.length === 0 ? (
          <div className="card-body">
            <p className="muted">No reservation for this brand.</p>
          </div>
        ) : (
          <div className="table-wrap">
            <table>
              <caption>Synthetic credit reservations</caption>
              <thead>
                <tr>
                  <th scope="col">Reservation</th>
                  <th scope="col">State</th>
                  <th scope="col" className="num">Reserved</th>
                  <th scope="col" className="num">Settled</th>
                  <th scope="col">Release reason</th>
                  <th scope="col">Usage record</th>
                  <th scope="col">Closed</th>
                </tr>
              </thead>
              <tbody>
                {res.map((r, i) => (
                  <tr key={r.reservation_id ?? i} data-testid="w30-reservation" data-state={r.state}>
                    <th scope="row">{r.reservation_id ? <code title={r.reservation_id}>{shortId(r.reservation_id)}</code> : null}</th>
                    <td>{humanize(r.state)}</td>
                    <td className="num"><Credits value={r.amount_microcredits} /></td>
                    <td className="num"><Credits value={r.settled_microcredits} /></td>
                    <td>{r.release_reason ?? null}</td>
                    <td>{r.usage_record_id ? <code title={r.usage_record_id}>{shortId(r.usage_record_id, 10)}</code> : null}</td>
                    <td>{r.closed_at ? formatUtc(r.closed_at) : r.state === "RESERVED" ? "open" : null}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}

function Rate({ e }: { e: CreditPriceEntryOut }) {
  if (e.rate_microcredits !== null && e.rate_microcredits !== undefined) return <Credits value={e.rate_microcredits} />;
  if (e.rate_status === "PENDING_OWNER") {
    return (
      <span className="pill warn" data-testid="pending-owner-rate" title="No rate: the owner has not set one. Never shown as 0.">
        Pending owner
      </span>
    );
  }
  return null;
}

function spreadText(g: Record<string, unknown> | null | undefined): string | null {
  if (!g) return null;
  const v = g.gross_spread_microcredits;
  const label = typeof g.label === "string" ? g.label : "gross spread";
  if (typeof v === "number") return `${formatInt(v)} µcr · ${label}`;
  return typeof g.status === "string" ? g.status : null;
}

function PriceBook({ b, client }: { b: CreditPriceBookOut; client: boolean }) {
  const internal = b.audience === "internal" && !client;
  const def = b.credit_definition;
  return (
    <section className="card" data-testid="w30-price-book" data-audience={b.audience}>
      <div className="card-head">
        <div>
          <h2>
            Price book <SyntheticLabel />
          </h2>
          <p>
            Synthetic or pending-owner rates per unit, in synthetic credits. No entry is a commercial price; changes apply prospectively only.
            {internal ? " Supplier cost is internal and never shown to a client." : " Client view: supplier cost and spread are not available to you."}
          </p>
        </div>
        <span className="pill">{internal ? "Internal view" : "Client view"}</span>
      </div>
      <div className="card-body stack">
        <dl className="kv" data-testid="w30-credit-definition">
          <Opt label="Unit" value={typeof def.unit === "string" ? def.unit : null} />
          <Opt label="Conversion" value={typeof def.credits_per_unit === "string" ? def.credits_per_unit : null} />
          <Opt label="Monetary value" value={typeof def.monetary_value_status === "string" ? def.monetary_value_status : null} />
          <Opt label="Commercial" value={def.commercial === false ? "no" : null} />
        </dl>
      </div>
      {b.items.length === 0 ? (
        <div className="card-body">
          <p className="muted">No price-book entry for this brand.</p>
        </div>
      ) : (
        <div className="table-wrap">
          <table>
            <caption>Price list in test credits (no real prices)</caption>
            <thead>
              <tr>
                <th scope="col">Unit</th>
                <th scope="col" className="num">Version</th>
                <th scope="col">Rate status</th>
                <th scope="col" className="num">Rate</th>
                {internal && <th scope="col" className="num">Cost of the supplier (internal, for tests)</th>}
                {internal && <th scope="col">Gross spread (not net profit)</th>}
                <th scope="col">Pricing review</th>
                <th scope="col">Effective from</th>
              </tr>
            </thead>
            <tbody>
              {b.items.map((e) => (
                <tr key={`${e.unit_key}:${e.version}`} data-testid="w30-price-entry" data-rate-status={e.rate_status}>
                  <th scope="row">{e.unit_key}</th>
                  <td className="num">v{e.version}</td>
                  <td>{humanize(e.rate_status)}</td>
                  <td className="num" data-testid="w30-rate">
                    <Rate e={e} />
                  </td>
                  {internal && (
                    <td className="num" data-testid="w30-supplier-cost">
                      <Credits value={e.supplier_cost_microcredits} />
                    </td>
                  )}
                  {internal && <td>{spreadText(e.gross_spread)}</td>}
                  <td>{e.approval_decision ? humanize(e.approval_decision) : "pending a human"}</td>
                  <td>{e.effective_from ? formatUtc(e.effective_from) : null}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function recordLine(x: Record<string, unknown>): string {
  return Object.entries(x)
    .filter(([, v]) => v !== null && v !== undefined && typeof v !== "object")
    .map(([k, v]) => `${humanize(k).toLowerCase()}: ${String(v)}`)
    .join(" · ");
}

function CreditRun({ r }: { r: CreditRunResult }) {
  return (
    <RunCard
      run={{ ...r, approval_id: r.approval_id ?? null }}
      testId="w30-run"
      title={
        <>
          Credit ledger run <SyntheticLabel />
        </>
      }
      approvalWhat="the pricing review of the proposed price versions (synthetic; nothing becomes commercial)"
      stepsFallback={<p className="muted">The price list, the credits, the settlement and the review stand below; single steps are not recorded.</p>}
    >
      <dl className="kv">
        <Opt label="Price book" value={r.price_book_decision ? humanize(r.price_book_decision) : null} />
        <Opt label="Review" value={r.review_decision ? humanize(r.review_decision) : null} />
        <Opt label="Reconciliation after" value={r.reconciliation_state ? humanize(r.reconciliation_state) : null} />
        <dt>Billing</dt>
        <dd data-testid="w30-billed">activated: {r.activated ? "yes" : "no"} · billed: {r.billed ? "yes" : "no"}</dd>
      </dl>
      <div className="grid grid-2">
        <div className="stack">
          <h3>Proposed price versions</h3>
          <ItemList none="None." items={(r.proposed_versions ?? []).map(recordLine)} />
        </div>
        <div className="stack">
          <h3>Ledger operations</h3>
          <ItemList none="None." items={(r.ledger_results ?? []).map(recordLine)} />
        </div>
        <div className="stack">
          <h3>Held operations and price errors</h3>
          <ItemList none="None." items={[...(r.held ?? []), ...(r.price_errors ?? [])]} />
        </div>
        <div className="stack">
          <h3>Review findings</h3>
          <ItemList none="None." items={(r.findings ?? []).map((f) => recordLine(f))} />
        </div>
      </div>
    </RunCard>
  );
}

function Section<T>({ s, onRetry, children }: { s: SandboxState<T>; onRetry: () => void; children: (d: T) => ReactNode }) {
  if (s.status === "error" && s.error) {
    if (isForbidden(s.error)) {
      return (
        <Notice tone="warn">
          This part of the credit ledger needs an internal team role; your account cannot read it ({s.error.error_code}).
        </Notice>
      );
    }
    return <ConnectionError error={s.error} onRetry={onRetry} />;
  }
  if (!s.data) return <LoadingState label="Loading…" rows={2} />;
  return <>{children(s.data)}</>;
}

export function CreditsView({ mode }: { mode: ApiMode }) {
  const offline = mode === "offline-demo";
  const actorId = useActor(mode);
  const block = roleBlock(useActorRoles(mode), ROLE_REQUIREMENTS.creditRun);
  const { portal } = useShellStatus();
  const kind = portalKind(portal.status === "ok" ? portal.data : null);
  const client = kind === "client" || kind === "client_viewer";
  const brands = useConsoleResource<BrandList>(mode, sandboxApi.brands, MOCK_WORKFLOW_BRANDS);
  const [chosen, setChosen] = useState("");
  const brand = pickBrand(brands.state.data?.items, chosen);
  // a run names its brand in the body only: for a person of several chosen brands the page says which one is open
  useEffect(() => {
    setOpenBrand(brand || null);
    return () => setOpenBrand(null);
  }, [brand]);
  const wallet = useConsoleResource<CreditWalletOut>(mode, useCallback(() => (brand ? usageApi.creditWallet(brand) : noBrand<CreditWalletOut>()), [brand]), MOCK_CREDIT_WALLET);
  const ledger = useConsoleResource<CreditLedgerOut>(mode, useCallback(() => (brand ? usageApi.creditLedger(brand) : noBrand<CreditLedgerOut>()), [brand]), MOCK_CREDIT_LEDGER);
  const recon = useConsoleResource<CreditReconciliationOut>(mode, useCallback(() => (brand ? usageApi.creditReconciliation(brand) : noBrand<CreditReconciliationOut>()), [brand]), MOCK_CREDIT_RECONCILIATION);
  const book = useConsoleResource<CreditPriceBookOut>(mode, useCallback(() => (brand ? usageApi.creditPriceBook(brand) : noBrand<CreditPriceBookOut>()), [brand]), MOCK_CREDIT_PRICE_BOOK);
  const runs = useConsoleResource<CreditRunList>(mode, useCallback(() => (brand ? usageApi.creditRuns(brand) : noBrand<CreditRunList>()), [brand]), MOCK_CREDIT_RUNS);
  const retryAll = useRetryAll(brands.retry, wallet.retry, ledger.retry, recon.retry, book.retry, runs.retry);
  if (brands.state.status === "error" && brands.state.error) {
    return (
      <>
        <Header />
        <ConnectionError error={brands.state.error} onRetry={retryAll} />
      </>
    );
  }
  if (!brands.state.data) {
    return (
      <>
        <Header />
        <LoadingState label="Loading credit ledger…" rows={3} />
      </>
    );
  }
  if (!brand) {
    return (
      <>
        <Header />
        <EmptyState icon="inbox" title="No brand to show">The credit ledger is per brand; your account may see none.</EmptyState>
      </>
    );
  }
  const refresh = () => {
    for (const r of [wallet, ledger, recon, book, runs]) r.refresh();
  };
  if (wallet.state.data?.wallet_of === "client" && wallet.state.data.brand_id === brand)
    return (
      <>
        <Header onRefresh={refresh} client />
        <div className="stack">
          <BrandSelect id="w30-brand" brands={brands.state.data.items} value={brand} onChange={setChosen} />
          <ClientLedger key={brand} w={wallet.state.data} ledger={ledger.state.data} recon={recon.state.data} runs={runs.state.data?.items ?? []} unread={([[ledger, "entries"], [recon, "the check of the balance"], [runs, "earlier records"]] as const).filter(([x]) => x.state.status === "error").map(([, name]) => name)} block={block} totals={!wallet.state.data.wallet_exists || typeof wallet.state.data.available_microcredits === "number"} onDone={refresh} />
        </div>
      </>
    );
  if (client && isForbidden(wallet.state.error))
    return (
      <>
        <Header onRefresh={refresh} client />
        <div className="stack">
          <BrandSelect id="w30-brand" brands={brands.state.data.items} value={brand} onChange={setChosen} />
          <Notice tone="info">
            <span data-testid="credits-no-access">
              {wallet.state.error?.error_code === "SCOPE_DENIED"
                ? "The credits of a brand are shown to people who have access to the whole brand. An administrator of your organization decides about access."
                : "The credits of a brand are shown to its editors, publishers and approvers. An administrator of your organization decides about roles."}
            </span>
          </Notice>
        </div>
      </>
    );
  if (client && !wallet.state.data && wallet.state.status !== "error")
    return (
      <>
        <Header onRefresh={refresh} client />
        <LoadingState label="Reading your credits…" rows={3} />
      </>
    );
  return (
    <>
      <Header onRefresh={offline ? undefined : refresh} />
      <div className="stack">
        {offline ? null : <RealFigures what="credits" />}
        {offline && <OfflineSampleNotice what="wallet, ledger entries, reservations, price-book entries and runs" />}
        {!client ? (
          <Notice tone="info">
            Test credits are not money. What was used stands under <Link href="/usage">Usage Metering</Link>; what was really spent is on{" "}
            <Link href="/spend">Spend &amp; Usage</Link>.
          </Notice>
        ) : wallet.state.data ? (
          <Notice tone="info">
            <span data-testid="credits-none-yet">
              Your organization has no credits of its own yet. They come with a subscription, which the platform team starts; then they stand here. Until then a piece needs no credits, and this page
              keeps test credits, which are not money.
            </span>
          </Notice>
        ) : null}
        <BrandSelect id="w30-brand" brands={brands.state.data.items} value={brand} onChange={setChosen} />
        <Section s={wallet.state} onRetry={wallet.retry}>{(w) => <Wallet w={w} />}</Section>
        <Section s={recon.state} onRetry={recon.retry}>{(r) => <Reconciliation r={r} />}</Section>
        <Section s={ledger.state} onRetry={ledger.retry}>{(l) => <LedgerHistory l={l} />}</Section>
        <Section s={book.state} onRetry={book.retry}>{(b) => <PriceBook b={b} client={client} />}</Section>
        <OwnRecordsOnly>
          {block ? <Notice tone="info"><span data-testid="credits-missing">{block}</span></Notice> : <CreditRunForm brandId={brand} offline={offline} actorId={actorId} onDone={refresh} />}
        </OwnRecordsOnly>
        <Section s={runs.state} onRetry={runs.retry}>
          {(d) =>
            d.items.length === 0 ? (
              <EmptyState icon="activity" title="No credit ledger runs yet" testId="w30-empty">
                A run ends with an independent review of the price. The runs of this brand stand here.
              </EmptyState>
            ) : (
              <>
                {d.items.map((r) => (
                  <CreditRun key={r.execution_id} r={r} />
                ))}
              </>
            )
          }
        </Section>
      </div>
    </>
  );
}
