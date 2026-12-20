"use client";

/**
 * /production (Batch 9 lane 5): end-to-end production runs over the lane 3 API (/sandbox/v1/production/runs).
 * One click = one run with its own Idempotency-Key. The backend runs the deterministic stages (plan, draft, claims,
 * compliance, creative, local render, approval request, prepared-not-published) and reports holds honestly; this page
 * decides nothing. Publishing stays OFF and every asset is publish BLOCKED. Disabled with its reason while the endpoint
 * is absent (plain 404/405) and in Offline Demo Mode. Types are TODO-regen (see lib/production-client.ts).
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { BrandList } from "../../contracts/generated";
import { assetDownloadUrl, assetPreviewUrl, previewKind } from "../../lib/creative-client";
import { formatInt, formatUtc, humanize, shortId } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import type { Optional } from "../../lib/optional";
import { PRODUCTION_SCENARIOS, productionApi, type ProductionRun, type ProductionRunList, type ProductionScenario } from "../../lib/production-client";
import { sandboxApi } from "../../lib/sandbox-client";
import { pickBrand, useConsoleResource } from "../../lib/use-workflow";
import { MOCK_WORKFLOW_BRANDS } from "../../mock/workflows";
import { DevPrincipalSwitch } from "../DevPrincipalSwitch";
import { BrandSelect, errText, newKey } from "../forms/shared";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { Notice, PageHeader } from "../ui/primitives";
import { ResourceGate, SectionState } from "../ui/resource";
import { OfflineSampleNotice } from "../ui/workflow";

const OFFLINE: Optional<ProductionRunList> = { available: false, reason: "Offline Demo Mode: production runs need the backend" };

const SCENARIO_TEXT: Record<ProductionScenario, string> = {
  whatsapp: "WhatsApp post (W05/W06)",
  shorts: "YouTube Short (W08)",
  longform: "Long-form video (W09)",
  static: "Static creative (W06)",
  carousel: "Carousel (W10)",
};

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="Workspace · Production"
      title="Production Runs"
      subtitle="Run a content production end to end on the sandbox: plan, draft, claims, compliance, creative, local rendering and an approval request. Nothing is published, spent or sent to a provider from this page; holds are shown as holds."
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

function tone(status: string): "ok" | "warn" | "bad" {
  const s = status.toUpperCase();
  if (["FAILED", "ERROR", "REFUSED", "INPUT_INVALID"].some((x) => s.includes(x))) return "bad";
  if (["HELD", "HOLD", "BLOCKED", "PENDING", "SKIPPED", "WAITING"].some((x) => s.includes(x))) return "warn";
  return "ok";
}

function RunCard({ r, brand }: { r: ProductionRun; brand: string }) {
  const stages = Array.isArray(r.stages) ? r.stages : [];
  const assets = Array.isArray(r.assets) ? r.assets : [];
  return (
    <li className="card card-pad stack" style={{ boxShadow: "none" }} data-testid="production-run" data-status={r.status}>
      <div className="row">
        <strong className="grow">
          {r.scenario ? humanize(r.scenario) : "Scenario not reported"} · <code title={r.run_id}>{shortId(r.run_id, 12)}</code>
        </strong>
        <span className={`badge badge-${tone(r.status) === "ok" ? "ok" : tone(r.status) === "warn" ? "warn" : "bad"}`}>{humanize(r.status)}</span>
        <span className="badge badge-bad">publish: {r.publish ?? "BLOCKED"}</span>
        {r.synthetic !== false && <SyntheticLabel />}
      </div>
      <p className="small muted" style={{ margin: 0 }}>
        {r.created_at ? `${formatUtc(r.created_at)} · ` : ""}real provider calls {typeof r.real_provider_calls === "number" ? formatInt(r.real_provider_calls) : "Not reported"}
        {r.execution_id ? (
          <>
            {" "}
            · Central Brain execution <Link href="/runs">{shortId(r.execution_id, 12)}</Link>
          </>
        ) : null}
      </p>
      {stages.length > 0 && (
        <div className="table-wrap">
          <table data-testid="production-stages">
            <caption>Stages</caption>
            <thead>
              <tr>
                <th scope="col">Stage</th>
                <th scope="col">Status</th>
                <th scope="col">Reason</th>
              </tr>
            </thead>
            <tbody>
              {stages.map((s, i) => (
                <tr key={`${s.stage}-${i}`} data-status={s.status}>
                  <td>{humanize(s.stage)}</td>
                  <td>
                    <span className={`badge badge-${tone(s.status) === "ok" ? "ok" : tone(s.status) === "warn" ? "warn" : "bad"}`}>{humanize(s.status)}</span>
                  </td>
                  <td className="small">{s.reason ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {(r.holds ?? []).length > 0 && <Notice tone="warn">Holds: {(r.holds ?? []).join("; ")}</Notice>}
      {assets.length > 0 && (
        <ul className="stack" style={{ listStyle: "none", margin: 0, padding: 0 }}>
          {assets.map((a) => {
            const kind = previewKind(a.mime_type, a.mime_type);
            const pv = assetPreviewUrl(brand, a.asset_sha256);
            const dl = assetDownloadUrl(brand, a.asset_sha256);
            return (
              <li key={a.asset_sha256} className="stack" data-testid="production-asset" data-mime={a.mime_type}>
                <span className="small">
                  {humanize(a.role ?? "asset")} · {a.mime_type} · <code>{shortId(a.asset_sha256, 12)}</code> (rendered locally, publish BLOCKED)
                  {dl ? (
                    <>
                      {" "}
                      · <a href={dl} download={a.asset_sha256.slice(0, 12)}>Download</a>
                    </>
                  ) : null}
                </span>
                {pv && kind === "image" && (
                  // eslint-disable-next-line @next/next/no-img-element -- same-origin BFF bytes of the locally rendered artifact
                  <img src={pv} alt={a.label ?? `Rendered ${a.role ?? "asset"}`} style={{ maxWidth: "100%", maxHeight: 280, objectFit: "contain" }} />
                )}
                {pv && kind === "video" && <video src={pv} controls preload="metadata" style={{ maxWidth: "100%", maxHeight: 280 }} />}
                {pv && kind === "audio" && <audio src={pv} controls preload="metadata" />}
              </li>
            );
          })}
        </ul>
      )}
    </li>
  );
}

function StartForm({ brand, disabledReason, onStarted }: { brand: string; disabledReason: string | null; onStarted: (r: ProductionRun) => void }) {
  const id = useId();
  const [scenario, setScenario] = useState<ProductionScenario>("whatsapp");
  const [topic, setTopic] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const reason = disabledReason ?? (!brand ? "No brand in scope" : null);
  async function start() {
    setBusy(true);
    setError(null);
    try {
      onStarted(await productionApi.start({ brand_id: brand, scenario, topic: topic.trim() || null }, newKey()));
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="card" data-testid="production-start">
      <div className="card-head">
        <div>
          <h2>
            Start a production run <SyntheticLabel />
          </h2>
          <p>POST /sandbox/v1/production/runs with an Idempotency-Key per click. Model output is the deterministic mock unless a separately authorized evaluation is active.</p>
        </div>
      </div>
      <div className="card-body stack">
        <div className="form-grid">
          <div className="field">
            <label htmlFor={`${id}-s`}>Scenario</label>
            <select id={`${id}-s`} className="select" value={scenario} disabled={busy || !!reason} onChange={(e) => setScenario(e.target.value as ProductionScenario)} data-testid="production-scenario">
              {PRODUCTION_SCENARIOS.map((s) => (
                <option key={s} value={s}>
                  {SCENARIO_TEXT[s]}
                </option>
              ))}
            </select>
          </div>
          <div className="field span-2">
            <label htmlFor={`${id}-t`}>Topic (optional; the backend picks a configured one otherwise)</label>
            <input id={`${id}-t`} className="input" maxLength={200} value={topic} disabled={busy || !!reason} onChange={(e) => setTopic(e.target.value)} data-testid="production-topic" />
          </div>
        </div>
        <div className="btn-row">
          <button type="button" className="btn btn-primary" disabled={busy || !!reason} title={reason ?? ""} onClick={start} data-testid="production-submit">
            <Icon name="activity" size={14} /> {busy ? "Running…" : "Run production"}
          </button>
        </div>
        {reason && (
          <p className="small muted" data-testid="production-disabled-reason">
            {reason}.
          </p>
        )}
        {error && <Notice tone="bad">{error}</Notice>}
      </div>
    </section>
  );
}

export function ProductionView({ mode }: { mode: ApiMode }) {
  const offline = mode === "offline-demo";
  const brands = useConsoleResource<BrandList>(mode, sandboxApi.brands, MOCK_WORKFLOW_BRANDS);
  const [chosen, setChosen] = useState("");
  const brand = pickBrand(brands.state.data?.items, chosen);
  const load = useCallback(() => (brand ? productionApi.list(brand) : Promise.resolve<Optional<ProductionRunList>>({ available: false, reason: "no brand in scope" })), [brand]);
  const runs = useConsoleResource<Optional<ProductionRunList>>(mode, load, OFFLINE);
  const [latest, setLatest] = useState<ProductionRun | null>(null);
  return (
    <ResourceGate resources={[brands]} header={<Header />} loadingLabel="Loading production runs…" rows={2}>
      {() => {
        const d = runs.state.data;
        const disabledReason = offline ? "Offline Demo Mode: production runs need the backend" : d && !d.available ? `Production runs are not available: ${d.reason}` : null;
        return (
          <>
            <Header onRefresh={offline ? undefined : runs.refresh} />
            <div className="stack" data-testid="production">
              {offline && <OfflineSampleNotice what="production runs" />}
              <DevPrincipalSwitch mode={mode} />
              <BrandSelect id="production-brand" brands={brands.state.data?.items ?? []} value={brand} onChange={setChosen} />
              <StartForm
                brand={brand}
                disabledReason={disabledReason}
                onStarted={(r) => {
                  setLatest(r);
                  runs.refresh();
                }}
              />
              {latest && (
                <ul className="stack" style={{ listStyle: "none", margin: 0, padding: 0 }} data-testid="production-latest">
                  <RunCard r={latest} brand={brand} />
                </ul>
              )}
              <section className="card" data-testid="production-runs">
                <div className="card-head">
                  <div>
                    <h2>
                      Recent runs <SyntheticLabel />
                    </h2>
                    <p>GET /sandbox/v1/production/runs for the brand in scope.</p>
                  </div>
                </div>
                <div className="card-body">
                  <SectionState state={runs.state} retry={runs.retry} what="Production runs" contract="GET /sandbox/v1/production/runs?brand_id=" testId="production-runs-state">
                    {(list) =>
                      list.items.length === 0 ? (
                        <p className="muted small" data-testid="production-empty">
                          No production run yet for this brand.
                        </p>
                      ) : (
                        <ul className="stack" style={{ listStyle: "none", margin: 0, padding: 0 }}>
                          {list.items.map((r) => (
                            <RunCard key={r.run_id} r={r} brand={brand} />
                          ))}
                        </ul>
                      )
                    }
                  </SectionState>
                </div>
              </section>
            </div>
          </>
        );
      }}
    </ResourceGate>
  );
}
