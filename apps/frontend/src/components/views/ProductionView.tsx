"use client";

/**
 * /production (Batch 9 lane 5 over lane 3's /sandbox/v1/production/*): start a production run (Idempotency-Key per
 * click), list run summaries, expand one to its 19 stages (GET /runs/{id}) with status, reason and provenance kind.
 * Only provenance kind `real` is ever called AI-generated. `waiting_for` links to /approvals for an approval; Advance
 * (POST /runs/{id}/advance) is offered only to the requester and the backend decides. ai_mode `real` is never offered
 * (disabled with its reason). Nothing is published (published: false); every asset is publish BLOCKED.
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { BrandList, ContextResponse, StepAsset } from "../../contracts/generated";
import { executionHref } from "../../lib/executions-client";
import { formatUtc, humanize, shortId } from "../../lib/format";
import { NOT_REPORTED } from "../../lib/reported";
import type { ApiMode } from "../../lib/mode";
import type { Optional } from "../../lib/optional";
import {
  CONSOLE_AI_MODES,
  PRODUCTION_PIPELINES,
  REAL_MODE_REASON,
  isAwaiting,
  isWorking,
  productionApi,
  provenanceKind,
  provenanceOrigin,
  provenanceText,
  readAi,
  readMedia,
  readWaiting,
  RUNS_SHOWN,
  type ProductionPipeline,
  type ProductionRunList,
  type ProductionRunOut,
  type ProductionRunSummary,
} from "../../lib/production-client";
import { sandboxApi } from "../../lib/sandbox-client";
import { pickBrand, useConsoleResource } from "../../lib/use-workflow";
import { libraryHref, stepItem, viewingOrder } from "../../lib/run-files";
import type { Background } from "../../lib/storyboard";
import { usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { validateWire } from "../../contracts/validate";
import { opaqueFor, SandboxApiError } from "../../lib/sandbox-client";
import { MOCK_PRODUCTION_RUN, MOCK_PRODUCTION_RUNS } from "../../mock/production";
import { MOCK_CONTEXT } from "../../mock/session";
import { MOCK_WORKFLOW_BRANDS } from "../../mock/workflows";
import { OwnRecordsOnly } from "../ClientReadGate";
import { DevPrincipalSwitch } from "../DevPrincipalSwitch";
import { BrandSelect, errText, newKey } from "../forms/shared";
import { MediaDeck } from "../m43/MediaViewer";
import { BackgroundField } from "../m44/BackgroundField";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { Notice, PageHeader } from "../ui/primitives";
import { ResourceGate, SectionState } from "../ui/resource";
import { PieceCredits } from "../m45/commercial/PieceCredits";
import { OfflineSampleNotice } from "../ui/workflow";
import { ProductionActivityPanel, ProductionRecovery } from "./ProductionActivity";
import { StageProgress, countsFrom } from "../ui/StageProgress";
import { ProductionPipelinePanel } from "./ProductionPipelinePanel";

const LIST_SAMPLE: Optional<ProductionRunList> = { available: true, data: MOCK_PRODUCTION_RUNS };

function offlineProductionSample(): Promise<Optional<ProductionRunList>> {
  const v = validateWire(MOCK_PRODUCTION_RUNS, "$", opaqueFor("production/runs"));
  if (!v.ok) return Promise.reject(new SandboxApiError(`Offline sample violates the snake_case/UTC wire contract: ${v.errors[0]}`, 0, "WIRE_CONTRACT", null, false));
  return Promise.resolve(LIST_SAMPLE);
}

const PIPELINE_TEXT: Record<ProductionPipeline, string> = {
  whatsapp: "WhatsApp post",
  shorts: "YouTube Short",
  longform: "Long-form video",
  static: "Static creative",
  carousel: "Carousel",
  article: "Article",
};

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="Production"
      title="Production Runs"
      subtitle="Produce one piece from research to a finished result and follow each step. The result waits for approval; nothing is published from this page."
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

function badge(status: string): string {
  const s = status.toUpperCase();
  if (["FAILED", "REJECTED", "BLOCKED"].some((x) => s.includes(x))) return "badge-bad";
  if (["HELD", "HOLD", "PENDING", "WAITING", "AWAITING", "RUNNING", "NOT_APPLICABLE"].some((x) => s.includes(x))) return "badge-warn";
  return "badge-ok";
}

/** Every file the stages recorded, once, in the viewer that every page uses. */
function RunFiles({ run, brand }: { run: ProductionRunOut; brand: string }) {
  const [index, setIndex] = useState(0);
  const seen = new Set<string>();
  const assets = new Map((run.assets ?? []).map((a) => [a.asset_sha256, a]));
  const files = run.stages.flatMap(readMedia).filter((m) => !seen.has(m.sha) && seen.add(m.sha));
  const items = viewingOrder(
    files.map((m) => ({ sha256: m.sha, mime_type: m.mime, role: assets.get(m.sha)?.role ?? null, synthetic: assets.get(m.sha)?.synthetic ?? true, in_content: false })) as StepAsset[],
  ).map((f, i, all) => stepItem(f, { contentId: null, tenant: null, brand }, all));
  if (!items.length) return null;
  const at = Math.min(index, items.length - 1);
  return (
    <div data-testid="production-media">
      <MediaDeck items={items} index={at} onIndex={setIndex} title="Files of this run">
        <Link className="btn btn-sm" href={libraryHref(items[at].id, null, brand)}>
          Media library
        </Link>
      </MediaDeck>
    </div>
  );
}

function RunDetail({ run, brand, actorId, offline, onChanged }: { run: ProductionRunOut; brand: string; actorId: string | null; offline: boolean; onChanged: (r: ProductionRunOut) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const waiting = readWaiting(run.waiting_for);
  const ai = readAi(run.ai);
  const requester = !!actorId && actorId === run.requested_by;
  let advanceReason: string | null = null;
  if (offline) advanceReason = "Offline Demo Mode: advancing needs the system";
  else if (!requester) advanceReason = `Only the requester (${run.requested_by}) can advance this run`;
  else if (!isAwaiting(run.run_status)) advanceReason = `Nothing to advance: the run is ${humanize(run.run_status)}`;
  async function advance() {
    setBusy(true);
    setError(null);
    try {
      onChanged(await productionApi.advance(run.run_id, newKey()));
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="stack" data-testid="production-detail" data-status={run.run_status}>
      <p className="small" style={{ margin: 0 }}>
        {run.workflow_id} · channel {run.channel_id} · requested by {run.requested_by} · updated {formatUtc(run.updated_at)} · published{" "}
        <strong data-testid="production-published">{run.published === false ? "no" : run.published === undefined ? NOT_REPORTED : "UNEXPECTED"}</strong>
      </p>
      {waiting && (
        <Notice tone="warn">
          <span data-testid="production-waiting">
            Waiting for stage <strong>{humanize(waiting.stage ?? "not reported")}</strong>
            {waiting.reason ? `: ${waiting.reason}` : ""}
            {waiting.approval_id ? (
              <>
                {" "}
                — approval <code>{shortId(waiting.approval_id, 12)}</code> is decided by a different, independent approver in <Link href="/approvals">Approvals</Link>.
              </>
            ) : null}
          </span>
        </Notice>
      )}
      {!offline ? (
        <p className="btn-row" style={{ margin: 0 }}>
          <Link className="btn btn-sm btn-primary" href={executionHref("production", run.run_id)} data-testid="production-open-canvas">
            {isWorking(run.run_status) ? "Watch it live" : "See every step"}
          </Link>
        </p>
      ) : null}
      {offline ? null : <RunFiles run={run} brand={brand} />}
      {run.activity && <ProductionActivityPanel a={run.activity} />}
      <OwnRecordsOnly><ProductionRecovery run={run} actorId={actorId} offline={offline} /></OwnRecordsOnly>
      <ProductionPipelinePanel run={run} />
      <p className="small" style={{ margin: 0 }} data-testid="production-ai" data-effective={ai.effective ?? ""}>
        AI mode requested {ai.requested ?? "not reported"}, effective {ai.effective ?? "not reported"}.
        {ai.refusals.length > 0 ? ` Real-execution gate refusals: ${ai.refusals.join("; ")}.` : " No real-execution gate refusal recorded."}
      </p>
      <div className="table-wrap">
        <table data-testid="production-stages">
          <caption>Stages (provenance: only “real” is AI-generated)</caption>
          <thead>
            <tr>
              {["#", "Stage", "Status", "Reason", "Provenance"].map((h) => (
                <th key={h} scope="col">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {run.stages.map((s) => {
              const kind = provenanceKind(s);
              return (
                <tr key={s.index} data-testid="production-stage" data-status={s.status} data-provenance={kind ?? "unknown"}>
                  <td>{s.index}</td>
                  <td>{s.name}</td>
                  <td>
                    <span className={`badge ${badge(s.status)}`}>{humanize(s.status)}</span>
                  </td>
                  <td className="small">
                    {s.reason || "—"}
                  </td>
                  <td className="small">
                    {provenanceText(kind)}
                    {(() => {
                      const o = provenanceOrigin(s);
                      return o.origin || o.answer_source ? (
                        <div className="cell-sub" data-testid="production-stage-origin">
                          origin {o.origin ?? "not reported"}
                          {o.answer_source ? ` · answer source ${o.answer_source}` : ""}
                          {o.ai_generated ? " · AI-generated" : ""}
                        </div>
                      ) : null;
                    })()}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="btn-row">
        <button type="button" className="btn" disabled={busy || !!advanceReason} title={advanceReason ?? ""} onClick={advance} data-testid="production-advance">
          <Icon name="refresh" size={14} /> {busy ? "Advancing…" : "Advance"}
        </button>
      </div>
      {advanceReason && (
        <p className="small muted" data-testid="production-advance-reason">
          {advanceReason}. The system decides whether the run can continue.
        </p>
      )}
      {error && <Notice tone="bad">{error}</Notice>}
    </div>
  );
}

function RunRow({ s, brand, actorId, offline, initial }: { s: ProductionRunSummary; brand: string; actorId: string | null; offline: boolean; initial?: ProductionRunOut | null }) {
  const [open, setOpen] = useState(!!initial);
  const [run, setRun] = useState<ProductionRunOut | null>(initial ?? null);
  const [error, setError] = useState<string | null>(null);
  async function toggle() {
    if (open) return setOpen(false);
    setOpen(true);
    setError(null);
    try {
      setRun(offline ? MOCK_PRODUCTION_RUN : await productionApi.get(s.run_id));
    } catch (e) {
      setError(errText(e));
    }
  }
  const status = run?.run_status ?? s.run_status;
  const follow = useCallback(() => {
    productionApi.get(s.run_id).then(setRun, () => undefined); // the next look tries again
  }, [s.run_id]);
  usePoll(follow, 3_000, !offline && isWorking(status));
  return (
    <li className="card card-pad stack" style={{ boxShadow: "none" }} data-testid="production-run" data-status={status} data-run={s.run_id}>
      <div className="row">
        <strong className="grow">
          {PIPELINE_TEXT[s.pipeline] ?? s.pipeline} · {s.topic} · <code title={s.run_id}>{shortId(s.run_id, 12)}</code>
        </strong>
        <span className={`badge ${badge(status)}`}>{humanize(status)}</span>
        <span className="badge badge-bad">publish: BLOCKED</span>
        <button type="button" className="btn btn-sm" onClick={toggle} aria-expanded={open} data-testid="production-run-toggle">
          {open ? "Hide stages" : "Show stages"}
        </button>
      </div>
      <p className="small muted" style={{ margin: 0 }}>
        {formatUtc(s.created_at)}
      </p>
      {isWorking(status) ? (
        <p className="small" style={{ margin: 0 }} role="status" data-testid="production-working">
          <span className="spinner" aria-hidden="true" /> {status === "QUEUED" ? "Waiting for a worker." : "Working."} You can leave this page: the run goes on. <Link href={executionHref("production", s.run_id)}>Watch it live</Link>
        </p>
      ) : null}
      <StageProgress counts={countsFrom(run ?? s)} testId="production-progress" />
      {open && error && <Notice tone="bad">{error}</Notice>}
      {open && !run && !error && <p className="small muted">Loading stages…</p>}
      {open && run && <RunDetail run={run} brand={brand} actorId={actorId} offline={offline} onChanged={setRun} />}
    </li>
  );
}

function StartForm({ brand, disabledReason, onStarted }: { brand: string; disabledReason: string | null; onStarted: (r: ProductionRunOut) => void }) {
  const id = useId();
  const [pipeline, setPipeline] = useState<ProductionPipeline>("whatsapp");
  const [aiMode, setAiMode] = useState<(typeof CONSOLE_AI_MODES)[number]>("mock");
  const [topic, setTopic] = useState("");
  const [background, setBackground] = useState<Background>("auto");
  const [wordsOnly, setWordsOnly] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [started, setStarted] = useState(0);
  const t = topic.trim();
  const words = wordsOnly && pipeline === "whatsapp";
  const article = pipeline === "article"; // always words only: the server says so too
  const reason = disabledReason ?? (!brand ? "Choose a brand first" : t && (t.length < 3 || t.length > 200) ? "A topic needs 3 to 200 characters" : null);
  async function start() {
    setBusy(true);
    setError(null);
    try {
      onStarted(await productionApi.start({ brand_id: brand, pipeline, ai_mode: aiMode, ...(t ? { topic: t } : {}), ...(words ? { text_only: true } : background !== "auto" && !article ? { design: { background } } : {}) }, newKey()));
      setStarted((n) => n + 1);
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  const dis = busy || !!reason;
  return (
    <section className="card" data-testid="production-start">
      <div className="card-head">
        <div>
          <h2>
            Start a production run <SyntheticLabel />
          </h2>
          <p>The run is queued at once and works in the background; its progress appears below.</p>
        </div>
      </div>
      <div className="card-body stack">
        <div className="form-grid">
          <div className="field">
            <label htmlFor={`${id}-p`}>Pipeline</label>
            <select id={`${id}-p`} className="select" value={pipeline} disabled={busy || !!disabledReason} onChange={(e) => setPipeline(e.target.value as ProductionPipeline)} data-testid="production-pipeline">
              {PRODUCTION_PIPELINES.map((p) => (
                <option key={p} value={p}>
                  {PIPELINE_TEXT[p]}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor={`${id}-m`}>AI mode</label>
            <select id={`${id}-m`} className="select" value={aiMode} disabled={busy || !!disabledReason} onChange={(e) => setAiMode(e.target.value as (typeof CONSOLE_AI_MODES)[number])} data-testid="production-ai-mode">
              <option value="mock">Simulated (test data, not AI-generated)</option>
              <option value="deterministic">Deterministic (no model)</option>
              <option value="real" disabled>
                Real: {REAL_MODE_REASON}
              </option>
            </select>
          </div>
          {pipeline === "whatsapp" && (
            <label className="check-row">
              <input type="checkbox" checked={wordsOnly} disabled={busy || !!disabledReason} onChange={(e) => setWordsOnly(e.target.checked)} data-testid="production-text-only" />
              Words only: an update without a picture
            </label>
          )}
          {!words && !article && <BackgroundField value={background} onChange={setBackground} disabled={busy || !!disabledReason} testId="production-background" />}
          <div className="field span-2">
            <label htmlFor={`${id}-t`}>Topic (optional, 3–200 characters; the system uses its default otherwise)</label>
            <input id={`${id}-t`} className="input" maxLength={200} value={topic} disabled={busy || !!disabledReason} onChange={(e) => setTopic(e.target.value)} data-testid="production-topic" />
          </div>
        </div>
        {article && (
          <p className="small muted" style={{ margin: 0 }} data-testid="production-article-note">
            An article is words only. It has no day in the calendar, and it is not posted: publishing on a website is switched off.
          </p>
        )}
        <PieceCredits key={started} pipeline={pipeline} />
        <div className="btn-row">
          <button type="button" className="btn btn-primary" disabled={dis} title={reason ?? ""} onClick={start} data-testid="production-submit">
            <Icon name="activity" size={14} /> {busy ? "Starting…" : "Run production"}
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
  const ctx = useConsoleResource<ContextResponse>(mode, sandboxApi.context, MOCK_CONTEXT);
  const [chosen, setChosen] = useState("");
  const brand = pickBrand(brands.state.data?.items, chosen);
  // Offline: the sample passes the same wire check as a backend response, with the same opaque `counts` map
  // (stage status keys such as PASS are data, not wire keys).
  const load = useCallback(() => (offline ? offlineProductionSample() : productionApi.list()), [offline]);
  const runs = useSandbox<Optional<ProductionRunList>>("connected-sandbox", load);
  const [latest, setLatest] = useState<ProductionRunOut | null>(null);
  const actorId = ctx.state.data?.actor_id ?? null;
  return (
    <ResourceGate resources={[brands]} header={<Header />} loadingLabel="Loading production runs…" rows={2}>
      {() => {
        const d = runs.state.data;
        const disabledReason = offline ? "Offline Demo Mode: production runs need the system" : d && !d.available ? `Production runs are not available: ${d.reason}` : null;
        return (
          <>
            <Header onRefresh={offline ? undefined : runs.refresh} />
            <div className="stack" data-testid="production">
              {offline && <OfflineSampleNotice what="production runs" />}
              <DevPrincipalSwitch mode={mode} />
              <BrandSelect id="production-brand" brands={brands.state.data?.items ?? []} value={brand} onChange={setChosen} />
              <OwnRecordsOnly><StartForm
                brand={brand}
                disabledReason={disabledReason}
                onStarted={(r) => {
                  setLatest(r);
                  runs.refresh();
                }}
              /></OwnRecordsOnly>
              {latest && (
                <ul className="stack" style={{ listStyle: "none", margin: 0, padding: 0 }} data-testid="production-latest">
                  <RunRow
                    key={latest.run_id}
                    s={{ run_id: latest.run_id, run_status: latest.run_status, pipeline: latest.pipeline, brand_id: latest.brand_id, topic: latest.topic, counts: {}, created_at: latest.created_at, synthetic: true }}
                    brand={brand}
                    actorId={actorId}
                    offline={offline}
                    initial={latest}
                  />
                </ul>
              )}
              <section className="card" data-testid="production-runs">
                <div className="card-head">
                  <div>
                    <h2>
                      Recent runs <SyntheticLabel />
                    </h2>
                    <p>Runs of the chosen brand. Open one for its files and its stages.</p>
                  </div>
                </div>
                <div className="card-body">
                  <SectionState state={runs.state} retry={runs.retry} what="Production runs" contract="GET /sandbox/v1/production/runs" testId="production-runs-state">
                    {(list) => {
                      const items = list.items.filter((r) => !brand || r.brand_id === brand);
                      return items.length === 0 ? (
                        <p className="muted small" data-testid="production-empty">
                          No production run yet for this brand.
                        </p>
                      ) : (
                        <>
                          <ul className="stack" style={{ listStyle: "none", margin: 0, padding: 0 }}>
                            {items.map((r) => (
                              <RunRow key={r.run_id} s={r} brand={brand} actorId={actorId} offline={offline} />
                            ))}
                          </ul>
                          {list.items.length >= RUNS_SHOWN && (
                            <p className="small" data-testid="production-older">
                              These are the newest {RUNS_SHOWN}. <Link href="/executions">Older runs are in the list of all runs</Link>, with a search and filters.
                            </p>
                          )}
                        </>
                      );
                    }}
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
