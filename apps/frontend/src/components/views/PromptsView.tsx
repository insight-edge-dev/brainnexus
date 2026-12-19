"use client";

import { useCallback, useId, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import type { BrandList, PromptOptimizationList, PromptOptimizationResult, PromptRegistryOut, PromptRollbackResult } from "../../contracts/generated";
import { MOCK_PROMPT_OPTIMIZATIONS, MOCK_PROMPT_REGISTRY, MOCK_WORKFLOW_BRANDS } from "../../mock/workflows";
import { SandboxApiError, sandboxApi } from "../../lib/sandbox-client";
import { useRetryAll } from "../../lib/use-sandbox";
import { pickBrand, useConsoleResource } from "../../lib/use-workflow";
import { humanize, shortId } from "../../lib/format";
import { ConnectionError } from "../ConnectionError";
import { SyntheticLabel } from "../SyntheticLabel";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Icon } from "../ui/Icon";
import { EmptyState, KpiCard, LoadingState, Notice, PageHeader, StatusBadge } from "../ui/primitives";
import { PromptOptimizationForm } from "../forms/PromptOptimizationForm";
import { useActor } from "../forms/shared";
import { ItemList, KindBadge, OfflineSampleNotice, RunCard } from "../ui/workflow";

function newKey(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `k-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function errText(e: unknown): string {
  if (e instanceof SandboxApiError) return `${e.message} (${e.errorCode})`;
  return e instanceof Error ? e.message : "Unknown error";
}

function num(v: unknown): string {
  return typeof v === "number" ? String(v) : "—";
}

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="Operations · W21"
      title="Prompt Optimization"
      subtitle="A50 records the hypothesis (permitted evaluation data only), A51 builds a challenger with a limited, defect-mapped diff, A52 compares it with the incumbent on the same held-out fixtures (any regression or safety failure rejects), A53 classifies risk and holds it, A54 writes an immutable release with its rollback target and A40 the learning record. Nothing is promoted automatically: a human other than the requester approves in Approvals. Fixture results are synthetic; the sandbox runtime does not compose prompts from this registry."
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

function Scorecard({ s }: { s: Record<string, unknown> | null | undefined }) {
  if (!s) return <p className="muted" data-testid="w21-scorecard">No held-out comparison was run (the run stopped earlier).</p>;
  return (
    <div className="table-wrap" data-testid="w21-scorecard">
      <table className="table">
        <caption className="sr-only">Held-out comparison</caption>
        <thead>
          <tr>
            <th scope="col">Split</th>
            <th scope="col">Cases</th>
            <th scope="col">Incumbent mean</th>
            <th scope="col">Challenger mean</th>
            <th scope="col">Delta (± s.e.)</th>
            <th scope="col">Pass rate incumbent / challenger</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>{String(s.scored_split ?? "held_out")}{s.same_fixtures_for_both === true ? " (same fixtures for both)" : ""}</td>
            <td>{num(s.held_out_n)} held-out · {num(s.train_n)} train</td>
            <td>{num(s.baseline_mean)}</td>
            <td>{num(s.challenger_mean)}</td>
            <td>{num(s.mean_delta)} ± {num(s.standard_error)}</td>
            <td>{num(s.baseline_pass_rate)} / {num(s.challenger_pass_rate)}</td>
          </tr>
        </tbody>
      </table>
      <p className="muted">{typeof s.note === "string" ? s.note : "Synthetic sandbox harness results; never gate evidence."}</p>
    </div>
  );
}

function OptimizationDetail({ o }: { o: PromptOptimizationResult }) {
  return (
    <RunCard
      run={o}
      testId="w21-run"
      title={<>{o.target_role_id} / {o.target_capability_id} <SyntheticLabel /></>}
      approvalWhat="whether this release becomes the active version"
    >
      <dl className="kv">
        <dt>Research decision</dt>
        <dd>{humanize(o.research_decision) || "—"}</dd>
        <dt>Incumbent</dt>
        <dd><code>{o.incumbent_version_id ?? "—"}</code></dd>
        <dt>Challenger</dt>
        <dd><code>{o.candidate_version_id ?? "not built"}</code></dd>
        <dt>Recommendation</dt>
        <dd data-testid="w21-recommendation">{o.recommendation ?? "not reached"}{o.governance_decision ? ` · ${humanize(o.governance_decision)} (risk ${o.risk_class ?? "—"}, ${o.approval_level ?? "—"})` : ""}</dd>
        <dt>Release</dt>
        <dd>
          {o.release_id ? (
            <>
              <code>{o.release_id}</code> → <code>{o.version_id}</code> · rollback target <code data-testid="w21-rollback-target">{o.rollback_target_version_id}</code>
            </>
          ) : (
            "no release written"
          )}
        </dd>
        <dt>Active pointer</dt>
        <dd>{o.active_pointer_moved ? "moved" : "unchanged by this run (a human approval moves it; it has no runtime effect in the sandbox)"}</dd>
      </dl>
      <Scorecard s={o.scorecard} />
      <div className="stack">
        <h3>Regressions</h3>
        <ItemList none="No regression on the held-out fixtures." items={(o.regressions ?? []).map((r) => <code key={r}>{r}</code>)} />
        {o.retest && <p className="muted">Bounded re-evaluation requested: {Object.entries(o.retest).map(([k, v]) => `${humanize(k)} ${v}`).join(", ")}.</p>}
      </div>
    </RunCard>
  );
}

function RegistryCard({ reg, brandId, offline, onDone }: { reg: PromptRegistryOut; brandId: string; offline: boolean; onDone: () => void }) {
  const reasonId = useId();
  const [target, setTarget] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<PromptRollbackResult | null>(null);

  async function rollback() {
    if (!target) return;
    if (reason.trim().length < 3) {
      setError("A rollback needs a reason of at least 3 characters.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const out = await sandboxApi.rollbackPromptRelease(brandId, target, { reason: reason.trim() }, newKey());
      setDone(out);
      setTarget(null);
      setReason("");
      onDone();
    } catch (err) {
      setError(errText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card" data-testid="w21-registry">
      <div className="card-head">
        <div>
          <h2>
            Registry lineage {reg.role_id} / {reg.capability_id} <SyntheticLabel />
          </h2>
          <p>{reg.note}</p>
        </div>
      </div>
      <div className="card-body stack">
        <dl className="kv">
          <dt>Baseline</dt>
          <dd><code>{reg.baseline.version_id}</code> ({reg.baseline.source})</dd>
          <dt>Active version</dt>
          <dd data-testid="w21-active"><code>{reg.active.version_id}</code> ({reg.active.source}) · sha <code title={reg.active.prompt_sha256}>{shortId(reg.active.prompt_sha256)}</code></dd>
        </dl>
        {reg.releases.length === 0 ? (
          <p className="muted">No release for this instruction yet.</p>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">Release</th>
                  <th scope="col">State</th>
                  <th scope="col">Version → rollback target</th>
                  <th scope="col">Action</th>
                </tr>
              </thead>
              <tbody>
                {reg.releases.map((r) => (
                  <tr key={r.execution_id} data-testid="w21-release-row" data-state={r.state}>
                    <td><code>{r.release_id ?? shortId(r.execution_id)}</code></td>
                    <td><StatusBadge value={r.state === "APPROVED" ? "approved" : r.state === "PENDING_APPROVAL" ? "awaiting_approval" : r.state === "REJECTED" || r.state === "ROLLED_BACK" ? "rejected" : "idle"} label={humanize(r.state)} /></td>
                    <td className="muted">{r.version_id ?? "—"} → {r.rollback_target_version_id ?? "—"}</td>
                    <td>
                      {r.state === "APPROVED" ? (
                        <button type="button" className="btn btn-sm btn-danger" disabled={offline || busy} onClick={() => setTarget(r.execution_id)} data-testid="w21-rollback-button">
                          Roll back (human action)
                        </button>
                      ) : (
                        <span className="muted">{r.state === "PENDING_APPROVAL" ? "decide in Approvals" : "none"}</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="muted">
          Rollback is the one action on this page: it quarantines an approved release and returns the pointer to its recorded rollback target. Gates: {reg.gates.join("; ")}.
        </p>
        {error && <Notice tone="bad">{error}</Notice>}
        {done && (
          <Notice tone="ok">
            Release {done.release_id} quarantined; active pointer back to <code>{done.rolled_back_to}</code> (by {done.actor_id}).
          </Notice>
        )}
      </div>
      {target && (
        <ConfirmDialog
          title="Roll back an approved prompt release"
          confirmLabel="Roll back (W21)"
          confirmTone="danger"
          busy={busy}
          onConfirm={rollback}
          onCancel={() => setTarget(null)}
        >
          <p>This quarantines the release and moves the sandbox active pointer back to its rollback target. It changes no runtime prompt (production HOLD) and is recorded with your identity.</p>
          <div className="field">
            <label htmlFor={reasonId}>Reason (required)</label>
            <input id={reasonId} className="input" maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} data-testid="w21-rollback-reason" />
          </div>
          {error && <Notice tone="bad">{error}</Notice>}
        </ConfirmDialog>
      )}
    </section>
  );
}

function Registry({ mode, brandId, roleId, capabilityId, onDone }: { mode: ApiMode; brandId: string; roleId: string; capabilityId: string; onDone: () => void }) {
  const load = useCallback(() => sandboxApi.promptRegistry(brandId, roleId, capabilityId), [brandId, roleId, capabilityId]);
  const reg = useConsoleResource<PromptRegistryOut>(mode, load, MOCK_PROMPT_REGISTRY);
  if (reg.state.status === "error" && reg.state.error) return <ConnectionError error={reg.state.error} onRetry={reg.retry} />;
  if (!reg.state.data) return <LoadingState label="Loading registry lineage…" rows={1} />;
  return (
    <RegistryCard
      reg={reg.state.data}
      brandId={brandId}
      offline={mode === "offline-demo"}
      onDone={() => {
        reg.refresh();
        onDone();
      }}
    />
  );
}

export function PromptsView({ mode }: { mode: ApiMode }) {
  const offline = mode === "offline-demo";
  const actorId = useActor(mode);
  const brands = useConsoleResource<BrandList>(mode, sandboxApi.brands, MOCK_WORKFLOW_BRANDS);
  const [chosen, setChosen] = useState("");
  const brand = pickBrand(brands.state.data?.items, chosen);
  const load = useCallback(
    () => (brand ? sandboxApi.promptOptimizations(brand) : Promise.resolve<PromptOptimizationList>({ items: [], next_cursor: null, synthetic: true })),
    [brand],
  );
  const runs = useConsoleResource<PromptOptimizationList>(mode, load, MOCK_PROMPT_OPTIMIZATIONS);
  const retryAll = useRetryAll(brands.retry, runs.retry);
  const failed = [brands, runs].find((x) => x.state.status === "error");
  if (failed?.state.error) {
    return (
      <>
        <Header />
        <ConnectionError error={failed.state.error} onRetry={retryAll} />
      </>
    );
  }
  if (!brands.state.data || !runs.state.data) {
    return (
      <>
        <Header />
        <LoadingState label="Loading prompt optimizations…" rows={3} kpis={3} />
      </>
    );
  }
  const items = runs.state.data.items;
  const targets = Array.from(new Set(items.filter((i) => i.target_role_id && i.target_capability_id).map((i) => `${i.target_role_id}/${i.target_capability_id}`)));
  const pending = items.filter((i) => i.approval_id && (!i.approval_decision || i.approval_decision === "PENDING")).length;
  return (
    <>
      <Header onRefresh={offline ? undefined : runs.refresh} />
      <div className="stack">
        {offline && <OfflineSampleNotice what="prompt optimization runs" />}
        {brands.state.data.items.length > 1 && (
          <div className="field">
            <label htmlFor="w21-brand">Brand</label>
            <select id="w21-brand" className="select" value={brand} onChange={(e) => setChosen(e.target.value)}>
              {brands.state.data.items.map((b) => <option key={b.brand_id} value={b.brand_id}>{b.name ?? b.brand_id}</option>)}
            </select>
          </div>
        )}
        <div className="grid grid-kpi">
          <KpiCard label="Runs listed" value={items.length} note="W21 runs of this brand" icon="refresh" />
          <KpiCard label="Releases pending a human" value={pending} note="Never promoted automatically" icon="clock" tone={pending ? "amber" : ""} testId="kpi-w21-pending" />
          <KpiCard label="Held" value={items.filter((i) => i.status === "HELD").length} note="Disallowed data, regression or protected edit" icon="ban" />
        </div>
        <Notice tone="info">
          Submitting an optimization needs fixture results recorded by a sandbox harness for both versions (form below); this console never computes a score and offers only the human rollback of an approved release.{" "}
          <KindBadge kind="NOT_ACTIVE" label="No runtime effect" />
        </Notice>
        {targets.map((t) => {
          const [roleId, capabilityId] = t.split("/");
          return <Registry key={`${brand}-${t}`} mode={mode} brandId={brand} roleId={roleId} capabilityId={capabilityId} onDone={runs.refresh} />;
        })}
        <PromptOptimizationForm brandId={brand} offline={offline} actorId={actorId} onDone={runs.refresh} />
        {items.length === 0 ? (
          <EmptyState icon="refresh" title="No prompt optimization runs yet" testId="w21-empty">
            A run starts from a measured defect and a held-out comparison; disallowed data sources are held before any candidate is built.
          </EmptyState>
        ) : (
          items.map((o) => <OptimizationDetail key={o.execution_id} o={o} />)
        )}
      </div>
    </>
  );
}
