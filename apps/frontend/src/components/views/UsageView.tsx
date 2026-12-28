"use client";

import Link from "next/link";
import { useCallback, useState, type ReactNode } from "react";
import type { ApiMode } from "../../lib/mode";
import type { BrandList, UsageRateCardList, UsageRecordList, UsageRecordOut, UsageRunList, UsageRunResult } from "../../contracts/generated";
import { MOCK_WORKFLOW_BRANDS } from "../../mock/workflows";
import { MOCK_USAGE_CONTROLS, MOCK_USAGE_RATE_CARDS, MOCK_USAGE_RECORDS, MOCK_USAGE_RUNS } from "../../mock/usage";
import { sandboxApi } from "../../lib/sandbox-client";
import { UNKNOWN, usageApi, type UsageControls } from "../../lib/usage-client";
import { useRetryAll } from "../../lib/use-sandbox";
import { pickBrand, useConsoleResource } from "../../lib/use-workflow";
import { formatUtc, humanize, shortId } from "../../lib/format";
import { OwnRecordsOnly, useClientRead } from "../ClientReadGate";
import { ConnectionError } from "../ConnectionError";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, LoadingState, PageHeader } from "../ui/primitives";
import { ItemList, OfflineSampleNotice, RunCard } from "../ui/workflow";
import { BrandSelect, useActor } from "../forms/shared";
import { clientLabel, isPlatformAdmin, useWorkspaceScope } from "../m37/common";
import { RealFigures } from "../m45/commercial/RealFigures";
import { useShellStatus } from "../shell/ShellStatus";
import { UsageRecordForm, UsageRunForm } from "./UsageForms";
import { UsageEvidenceForms } from "./UsageEvidenceForms";

/**
 * A decimal string from the backend, shown verbatim. The backend sentinel UNKNOWN is shown as "Unknown"
 * (never 0); an absent value (null/undefined) renders nothing at all: no derived or defaulted values.
 */
export function Amount({ value, unit }: { value: string | number | null | undefined; unit?: string | null }) {
  if (value === null || value === undefined || value === "") return null;
  if (value === UNKNOWN) {
    return (
      <span className="pill warn" data-testid="unknown-value" title="Unknown: missing quantity, rate or FX. Never shown as 0.">
        Unknown
      </span>
    );
  }
  return (
    <span data-testid="known-value">
      {String(value)}
      {unit ? ` ${unit}` : ""}
    </span>
  );
}

/** Origin of one record: the evidence class from `source` (recorded export) and the SYNTHETIC label from the
 * backend's own `synthetic` flag. A synthetic sample of a recorded export shows both. */
export function Origin({ synthetic, source }: { synthetic: boolean; source?: string | null }) {
  const recorded = source === "RECORDED_EXPORT" || source === "RECORDED" || (!synthetic && !source);
  return (
    <span className="chip-row">
      {recorded ? (
        <span className="pill info" data-testid="recorded-label" title="Recorded from an exported file; it proves nothing by itself.">
          Recorded
        </span>
      ) : null}
      {synthetic ? <SyntheticLabel /> : null}
    </span>
  );
}

/** A definition-list row that renders only when the backend returned the field (no placeholder values). */
export function Opt({ label, value, testId }: { label: string; value: ReactNode; testId?: string }) {
  if (value === null || value === undefined || value === "") return null;
  return (
    <>
      <dt>{label}</dt>
      <dd data-testid={testId}>{value}</dd>
    </>
  );
}

function yesNo(v: boolean | null | undefined): string | null {
  return v === null || v === undefined ? null : v ? "yes" : "no";
}

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="Insights"
      title="Usage Metering"
      subtitle="How much was used and what it would cost by the recorded price list. An amount, price or exchange rate nobody recorded stays marked as unknown. Nothing is paid here."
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

function Controls({ c }: { c: UsageControls }) {
  return (
    <section className="card" data-testid="w29-controls">
      <div className="card-head">
        <div>
          <h2>
            Metering rules (test settings) <SyntheticLabel />
          </h2>
          {c.note ? <p>{c.note}</p> : null}
        </div>
      </div>
      <div className="card-body stack">
        <dl className="kv">
          <Opt label="Target currency" value={c.target_currency} />
          <Opt label="Unknown marker" value={c.unknown} />
          <Opt label="Real spending in the practice ledger" value={c.real_spend_cap_microcredits === undefined ? null : `${c.real_spend_cap_microcredits} (none can be booked here)`} testId="w29-spend-cap" />
          <Opt label="Discrepancy owner role" value={c.billing_owner_role ? humanize(c.billing_owner_role) : null} testId="w29-billing-owner" />
          <Opt label="Outcomes" value={c.outcomes?.map(humanize).join(", ")} />
          <Opt label="Usage sources" value={c.sources?.map(humanize).join(", ")} />
          <Opt label="Rate sources" value={c.rate_sources?.map(humanize).join(", ")} />
        </dl>
        <ItemList none="No gates." items={c.gates ?? []} />
        {c.exceptions ? <p className="muted">Exceptions: {c.exceptions}</p> : null}
      </div>
    </section>
  );
}

function RecordsTable({ items }: { items: UsageRecordOut[] }) {
  return (
    <section className="card" data-testid="w29-records">
      <div className="card-head">
        <div>
          <h2>Usage records</h2>
          <p>Every counted request of this brand and of the whole organization. Failed and unfinished ones are listed too.</p>
        </div>
      </div>
      {items.length === 0 ? (
        <div className="card-body">
          <p className="muted" data-testid="w29-records-empty">No usage lines recorded for this brand.</p>
        </div>
      ) : (
        <div className="table-wrap">
          <table>
            <caption>Usage lines (recorded or synthetic evidence; not gate evidence)</caption>
            <thead>
              <tr>
                <th scope="col">Provider</th>
                <th scope="col">Role / capability</th>
                <th scope="col">Meter</th>
                <th scope="col" className="num">Quantity</th>
                <th scope="col">Outcome</th>
                <th scope="col">Source</th>
                <th scope="col">Origin</th>
                <th scope="col">Trace</th>
                <th scope="col">Brand</th>
                <th scope="col">Occurred</th>
              </tr>
            </thead>
            <tbody>
              {items.map((u) => (
                <tr key={u.usage_record_id} data-testid="w29-record" data-synthetic={String(u.synthetic)} data-outcome={u.outcome}>
                  <th scope="row">
                    {u.provider_id}
                    <div className="muted small">
                      <code title={u.usage_record_id}>{shortId(u.usage_record_id, 10)}</code>
                    </div>
                  </th>
                  <td data-testid="w29-attribution">{u.role_id || u.capability_id ? `${u.role_id ?? "—"} / ${u.capability_id ?? "—"}` : "not attributed"}</td>
                  <td>{u.meter}</td>
                  <td className="num" data-testid="w29-quantity">
                    <Amount value={u.quantity} unit={u.unit} />
                  </td>
                  <td>{humanize(u.outcome)}</td>
                  <td>{humanize(u.source)}</td>
                  <td>
                    <Origin synthetic={u.synthetic} source={u.source} />
                  </td>
                  <td>
                    {u.execution_id ? (
                      <>
                        run <code title={u.execution_id}>{shortId(u.execution_id)}</code>
                        {u.step_id ? ` · ${u.step_id}` : ""}
                      </>
                    ) : null}
                    {u.task_id ? <div className="muted small">task {u.task_id}</div> : null}
                  </td>
                  <td>{u.brand_id ?? "Tenant-shared"}</td>
                  <td>{u.occurred_at ? formatUtc(u.occurred_at) : null}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function RateCards({ data }: { data: UsageRateCardList }) {
  return (
    <section className="card" data-testid="w29-rate-cards">
      <div className="card-head">
        <div>
          <h2>Rate-card versions</h2>
          <p>Supplied rate evidence. A rate change is a new version; history is never rewritten. These are not prices offered to anyone.</p>
        </div>
      </div>
      {data.items.length === 0 ? (
        <div className="card-body">
          <p className="muted">No rate card has been supplied: every cost stays Unknown.</p>
        </div>
      ) : (
        <div className="table-wrap">
          <table>
            <caption>Rate-card versions (recorded or synthetic; not commercial prices)</caption>
            <thead>
              <tr>
                <th scope="col">Provider</th>
                <th scope="col">Meter</th>
                <th scope="col" className="num">Version</th>
                <th scope="col" className="num">Rate per unit</th>
                <th scope="col">Effective from</th>
                <th scope="col">Source</th>
                <th scope="col">Origin</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((r) => (
                <tr key={`${r.rate_card_id}:${r.version}`} data-testid="w29-rate-card">
                  <th scope="row">{r.provider_id}</th>
                  <td>
                    {r.meter} ({r.unit})
                  </td>
                  <td className="num">v{r.version}</td>
                  <td className="num">
                    <Amount value={r.rate_per_unit} unit={r.currency} />
                  </td>
                  <td>{r.effective_from ? formatUtc(r.effective_from) : null}</td>
                  <td>
                    {humanize(r.source)} <span className="muted small">{r.source_ref}</span>
                  </td>
                  <td>
                    <Origin synthetic={r.synthetic} source={r.source} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function UsageRun({ r }: { r: UsageRunResult }) {
  const shares = r.shares ?? [];
  const esc = r.escalations ?? [];
  return (
    <RunCard
      run={{ ...r, approval_id: r.approval_id ?? null }}
      testId="w29-run"
      title={
        <>
          Usage metering {r.period_start ? `${formatUtc(r.period_start)} → ${formatUtc(r.period_end)}` : "run"} <SyntheticLabel />
        </>
      }
      approvalWhat="whether this cost DNA and allocation are accepted (approval commits no spend)"
      stepsFallback={<p className="muted">What was counted, its price and how it was shared out stand below; single steps are not recorded.</p>}
    >
      <dl className="kv">
        <Opt label="Unique lines" value={r.unique_lines} />
        <Opt label="Duplicates ignored" value={r.duplicates_ignored} />
        <Opt label="Conflicts" value={r.conflicts} />
        <Opt label="Failed lines" value={r.failed_lines} />
        <Opt label="Incomplete lines" value={r.incomplete_lines} />
        <Opt label="Lines with unknown cost" value={r.unknown_lines} />
        <Opt label="Total (INR)" value={r.total_inr == null ? null : <Amount value={r.total_inr} />} testId="w29-total" />
        <Opt label="Known part of total (INR)" value={r.known_total_inr == null ? null : <Amount value={r.known_total_inr} />} />
        <Opt label="Cost DNA reconciled" value={yesNo(r.cost_dna_reconciled)} />
        <Opt label="Allocation" value={r.allocation_decision ? `${humanize(r.allocation_decision)}${r.allocation_balanced == null ? "" : r.allocation_balanced ? " · balanced" : " · not balanced"}` : null} />
        <Opt label="Shared by" value={r.allocation_basis_from === "stored_size" ? `what each brand stored${r.allocation_basis_measured_at ? ` (${formatUtc(r.allocation_basis_measured_at)})` : ""}` : r.allocation_basis_from === "supplied" ? "weights somebody typed" : null} testId="w29-basis" />
        <Opt label="Other brands" value={r.others_redacted ? "redacted (outside your scope)" : null} />
        <dt>Committed</dt>
        <dd data-testid="w29-committed">spend committed: {r.spend_committed ? "yes" : "no"} · published: {r.published ? "yes" : "no"}</dd>
      </dl>
      {shares.length > 0 && (
        <div className="table-wrap">
          <table data-testid="w29-shares">
            <caption>Allocation lines (shares sum exactly to the source total, or stay Unknown)</caption>
            <thead>
              <tr>
                <th scope="col">Brand</th>
                <th scope="col" className="num">Weight</th>
                <th scope="col" className="num">Share (INR)</th>
              </tr>
            </thead>
            <tbody>
              {shares.map((s) => (
                <tr key={s.brand_id} data-testid="w29-share">
                  <th scope="row">{s.brand_id}</th>
                  <td className="num">{s.weight}</td>
                  <td className="num">
                    <Amount value={s.share_inr} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="stack">
        <h3>Invoice discrepancies (escalated to the billing owner)</h3>
        {esc.length === 0 ? (
          <p className="muted">No discrepancy recorded for this run.</p>
        ) : (
          <ul className="stack" style={{ margin: 0, paddingLeft: "1.1rem" }}>
            {esc.map((e) => (
              <li key={e.escalation_key} data-testid="w29-escalation" data-status={e.status} data-auto-resolved={String(e.auto_resolved ?? false)}>
                <span className={`pill ${e.status === "OPEN" ? "warn" : ""}`} data-testid="w29-escalation-status">
                  {e.status}
                </span>{" "}
                {humanize(e.discrepancy_kind ?? e.kind)}
                {e.provider_id ? ` · ${e.provider_id}` : ""}
                {e.currency ? ` · ${e.currency}` : ""}
                {e.invoiced != null ? (
                  <>
                    {" "}· invoiced <Amount value={e.invoiced} />
                  </>
                ) : null}
                {e.metered != null ? (
                  <>
                    {" "}· metered <Amount value={e.metered} />
                  </>
                ) : null}
                <div className="muted small">
                  Routed to {humanize(e.owner_role)}. Open until that owner acts outside this console; never auto-resolved and nothing is adjusted here.
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
      <div className="stack">
        <h3>Problems</h3>
        <ItemList none="None reported." items={r.problems ?? []} />
      </div>
    </RunCard>
  );
}

const EMPTY_RECORDS: UsageRecordList = { items: [], next_cursor: null, synthetic: true };
const EMPTY_RUNS: UsageRunList = { items: [], next_cursor: null, synthetic: true };

/** The run of the usage meter for the client a platform administrator looks at; nobody else gets it here. */
function RunForClient({ brand, actorId, onDone }: { brand: { brand_id: string; name: string } | undefined; actorId: string | null; onDone: () => void }) {
  const { context } = useShellStatus();
  const scope = useWorkspaceScope("connected-sandbox");
  const read = useClientRead();
  const client = scope.client.state.data;
  if (!read || !brand || brand.brand_id !== read.brand_id || !client || client.tenant_id !== read.tenant_id || !isPlatformAdmin(context.data)) return null;
  return <UsageRunForm brandId={read.brand_id} offline={false} actorId={actorId} onDone={onDone} forClient={{ tenantId: read.tenant_id, client: clientLabel(client), brand: brand.name }} />;
}

export function UsageView({ mode }: { mode: ApiMode }) {
  const offline = mode === "offline-demo";
  const actorId = useActor(mode);
  const brands = useConsoleResource<BrandList>(mode, sandboxApi.brands, MOCK_WORKFLOW_BRANDS);
  const controls = useConsoleResource<UsageControls>(mode, usageApi.usageControls, MOCK_USAGE_CONTROLS);
  const rates = useConsoleResource<UsageRateCardList>(mode, usageApi.usageRateCards, MOCK_USAGE_RATE_CARDS);
  const [chosen, setChosen] = useState("");
  const brand = pickBrand(brands.state.data?.items, chosen);
  const loadRecords = useCallback(() => (brand ? usageApi.usageRecords(brand) : Promise.resolve(EMPTY_RECORDS)), [brand]);
  const loadRuns = useCallback(() => (brand ? usageApi.usageRuns(brand) : Promise.resolve(EMPTY_RUNS)), [brand]);
  const records = useConsoleResource<UsageRecordList>(mode, loadRecords, MOCK_USAGE_RECORDS);
  const runs = useConsoleResource<UsageRunList>(mode, loadRuns, MOCK_USAGE_RUNS);
  const retryAll = useRetryAll(brands.retry, controls.retry, rates.retry, records.retry, runs.retry);
  const all = [brands, controls, rates, records, runs];
  const failed = all.find((x) => x.state.status === "error");
  if (failed?.state.error) {
    return (
      <>
        <Header />
        <ConnectionError error={failed.state.error} onRetry={retryAll} />
      </>
    );
  }
  if (!brands.state.data || !controls.state.data || !rates.state.data || !records.state.data || !runs.state.data) {
    return (
      <>
        <Header />
        <LoadingState label="Loading usage metering…" rows={3} />
      </>
    );
  }
  const refresh = () => {
    records.refresh();
    runs.refresh();
    rates.refresh();
  };
  return (
    <>
      <Header onRefresh={offline ? undefined : refresh} />
      <div className="stack">
        {offline ? null : <RealFigures what="usage" />}
        {offline && <OfflineSampleNotice what="usage lines, rate cards and runs of the usage meter" />}
        <p className="muted">
          The zero-spend cap and gateway denials are on <Link href="/spend">Spend &amp; Usage</Link>; synthetic test credits are on <Link href="/credits">Credit Ledger</Link>.
        </p>
        <BrandSelect id="w29-brand" brands={brands.state.data.items} value={brand} onChange={setChosen} />
        <Controls c={controls.state.data} />
        <RecordsTable items={records.state.data.items} />
        <RateCards data={rates.state.data} />
        <OwnRecordsOnly><UsageRecordForm brandId={brand} offline={offline} actorId={actorId} onDone={refresh} /></OwnRecordsOnly>
        <OwnRecordsOnly><UsageRunForm brandId={brand} offline={offline} actorId={actorId} onDone={refresh} /></OwnRecordsOnly>
        {!offline && <RunForClient brand={brands.state.data.items.find((b) => b.brand_id === brand)} actorId={actorId} onDone={refresh} />}
        <UsageEvidenceForms mode={mode} />
        {runs.state.data.items.length === 0 ? (
          <EmptyState icon="activity" title="No usage metering runs yet" testId="w29-empty">
            A run of the usage meter ends with a named person who checks it. The runs of this brand stand here.
          </EmptyState>
        ) : (
          runs.state.data.items.map((r) => <UsageRun key={r.execution_id} r={r} />)
        )}
      </div>
    </>
  );
}
