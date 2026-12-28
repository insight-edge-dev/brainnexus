"use client";

import { useCallback, useEffect, useId, useState, type ReactNode } from "react";
import type { ApiMode } from "../../lib/mode";
import type { BrandList, PromptOptimizationList, PromptOptimizationResult, PromptRegistryOut, PromptRollbackResult, PromptTargetList, PromptTargetOut } from "../../contracts/generated";
import { MOCK_PROMPT_OPTIMIZATIONS, MOCK_PROMPT_REGISTRY, MOCK_PROMPT_TARGETS, MOCK_WORKFLOW_BRANDS } from "../../mock/workflows";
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
import { RoleNote, ScopeBar, useWorkspaceScope } from "../m37/common";
import { NoBrandInScope } from "../m41ld/common";
import { PromptStudio, VersionPieces } from "../m45/PromptStudio";
import { PromptTrials, VersionActions } from "../m45/PromptTrials";
import { useActor, usePropertyLimit, WHOLE_BRAND } from "../forms/shared";
import { ItemList, OfflineSampleNotice, RunCard } from "../ui/workflow";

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
      eyebrow="Operations"
      title="Instructions for the AI"
      subtitle="The instructions the AI follows for each kind of work, and how to improve them. A proposal names the fault, changes one part of the instruction and is compared with the present version on the same test cases. Another person decides in Approvals. An approved version is used from the next piece of this brand on, and can be taken back at any time."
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

/** "Editorial brief, Topic ideas": the kinds of work an instruction is used for, in words. */
function targetTitle(t: { used_for?: string[]; role_name?: string } | undefined, fallback: string): string {
  if (t?.used_for?.length) return t.used_for.join(", ");
  return t?.role_name || fallback;
}

function Targets({ items, chosen, onChoose }: { items: PromptTargetOut[]; chosen: string; onChoose: (key: string) => void }) {
  return (
    <section className="card" data-testid="w21-targets">
      <div className="card-head">
        <div>
          <h2>Instructions in use</h2>
          <p>Every instruction the AI follows for this brand. The fixed rules always apply; an approved version adds to them.</p>
        </div>
      </div>
      <div className="card-body table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th scope="col">Used for</th>
              <th scope="col">Followed by</th>
              <th scope="col">Version in use</th>
              <th scope="col">History</th>
            </tr>
          </thead>
          <tbody>
            {items.map((t) => {
              const key = `${t.role_id}/${t.capability_id}`;
              return (
                <tr key={key} data-testid="w21-target-row" data-target={key} data-active={t.active_version_id ? "release" : "rules"}>
                  <td>{t.used_for.join(", ")}</td>
                  <td>{t.role_name}</td>
                  <td>{t.active_version_id ? <>Approved version <code>{t.active_version_id.split("@").pop()}</code></> : "Fixed rules only"}
                    {t.not_used_for?.length ? <div className="cell-sub" data-testid="w21-not-used">Not used for {t.not_used_for.join(", ")}: the model changed since its test. Open the versions to test again.</div> : null}
                  </td>
                  <td>
                    <button type="button" className="btn btn-sm" aria-pressed={chosen === key} onClick={() => onChoose(chosen === key ? "" : key)} data-testid="w21-target-open">
                      {chosen === key ? "Hide" : "Show"} versions
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Scorecard({ s }: { s: Record<string, unknown> | null | undefined }) {
  if (!s) return <p className="muted" data-testid="w21-scorecard">No comparison was made (the proposal was stopped earlier).</p>;
  return (
    <div className="table-wrap" data-testid="w21-scorecard">
      <table className="table">
        <caption className="sr-only">Comparison on test cases that were kept aside</caption>
        <thead>
          <tr>
            <th scope="col">Compared on</th>
            <th scope="col">Cases</th>
            <th scope="col">Present version, average</th>
            <th scope="col">New version, average</th>
            <th scope="col">Difference (± error)</th>
            <th scope="col">Passed: present / new</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>Cases kept aside{s.same_fixtures_for_both === true ? " (the same for both versions)" : ""}</td>
            <td>{num(s.held_out_n)} kept aside · {num(s.train_n)} used while writing</td>
            <td>{num(s.baseline_mean)}</td>
            <td>{num(s.challenger_mean)}</td>
            <td>{num(s.mean_delta)} ± {num(s.standard_error)}</td>
            <td>{num(s.baseline_pass_rate)} / {num(s.challenger_pass_rate)}</td>
          </tr>
        </tbody>
      </table>
      <p className="muted">The results were typed in by a person and are marked as synthetic; they are never proof for a release.</p>
    </div>
  );
}

function OptimizationDetail({ o, name }: { o: PromptOptimizationResult; name: string }) {
  return (
    <RunCard
      run={o}
      testId="w21-run"
      title={<>{name} <SyntheticLabel /></>}
      approvalWhat="whether the AI uses this version from the next piece on"
    >
      <dl className="kv">
        <dt>Is the test data allowed?</dt>
        <dd>{humanize(o.research_decision) || "—"}</dd>
        <dt>Present version</dt>
        <dd><code>{o.incumbent_version_id ?? "—"}</code></dd>
        <dt>New version</dt>
        <dd><code>{o.candidate_version_id ?? "not written"}</code></dd>
        <dt>Recommendation</dt>
        <dd data-testid="w21-recommendation">{o.recommendation ? humanize(o.recommendation) : "not reached"}{o.governance_decision ? ` · ${humanize(o.governance_decision)} (risk: ${o.risk_class ?? "—"})` : ""}</dd>
        <dt>Written version</dt>
        <dd>
          {o.release_id ? (
            <>
              <code>{o.version_id}</code> · a rollback returns to <code data-testid="w21-rollback-target">{o.rollback_target_version_id}</code>
            </>
          ) : (
            "none"
          )}
        </dd>
        <dt>In use</dt>
        <dd>{o.approval_decision === "GO" ? "Approved: used from the next piece on, unless it was rolled back (see the versions above)." : "Not used. Only the approval of another person puts it in use."}</dd>
      </dl>
      <Scorecard s={o.scorecard} />
      <div className="stack">
        <h3>What got worse</h3>
        <ItemList none="Nothing got worse on the cases kept aside." items={(o.regressions ?? []).map((r) => <code key={r}>{r}</code>)} />
        {o.retest && <p className="muted">A new test was asked for: {Object.entries(o.retest).map(([k, v]) => `${humanize(k)} ${v}`).join(", ")}.</p>}
      </div>
    </RunCard>
  );
}

function RegistryCard({ reg, name, brandId, tenant, offline, onDone }: { reg: PromptRegistryOut; name: string; brandId: string; tenant: string | null; offline: boolean; onDone: () => void }) {
  const reasonId = useId();
  const [target, setTarget] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<PromptRollbackResult | null>(null);
  const limit = usePropertyLimit(offline ? "offline-demo" : "connected-sandbox", WHOLE_BRAND);

  async function rollback() {
    if (!target) return;
    if (reason.trim().length < 3) {
      setError("A rollback needs a reason of at least 3 characters.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const out = await sandboxApi.rollbackPromptRelease(brandId, target, { reason: reason.trim() }, newKey(), tenant);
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
            Versions: {targetTitle(reg, name)} <SyntheticLabel />
          </h2>
          <p>{reg.note}</p>
        </div>
      </div>
      <div className="card-body stack">
        <dl className="kv">
          <dt>Fixed rules</dt>
          <dd><code>{reg.baseline.version_id}</code></dd>
          <dt>Version in use</dt>
          <dd data-testid="w21-active"><code>{reg.active.version_id}</code> ({reg.active.source === "release" ? "approved version" : "fixed rules only"}) · check sum <code title={reg.active.prompt_sha256}>{shortId(reg.active.prompt_sha256)}</code></dd>
        </dl>
        {reg.releases.length === 0 ? (
          <p className="muted">No other version of this instruction yet.</p>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">Version</th>
                  <th scope="col">State</th>
                  <th scope="col">A rollback returns to</th>
                  <th scope="col">Used by</th>
                  <th scope="col">Action</th>
                </tr>
              </thead>
              <tbody>
                {reg.releases.map((r) => (
                  <tr key={r.execution_id} data-testid="w21-release-row" data-state={r.state}>
                    <td><code>{r.version_id ?? shortId(r.execution_id)}</code></td>
                    <td><StatusBadge value={r.state === "APPROVED" ? "approved" : r.state === "PENDING_APPROVAL" ? "awaiting_approval" : r.state === "REJECTED" || r.state === "ROLLED_BACK" ? "rejected" : "idle"} label={humanize(r.state)} /></td>
                    <td className="muted">{r.rollback_target_version_id ?? "—"}</td>
                    <td data-testid="w21-used-by">{r.used_by_runs ?? 0} {r.used_by_runs === 1 ? "run" : "runs"}</td>
                    <td>
                      {r.state === "APPROVED" ? (
                        <button type="button" className="btn btn-sm btn-danger" disabled={offline || busy || !!limit} onClick={() => setTarget(r.execution_id)} data-testid="w21-rollback-button">
                          Roll back
                        </button>
                      ) : (
                        <span className="muted">{r.state === "PENDING_APPROVAL" ? "Decide in Approvals" : "none"}</span>
                      )}
                      <VersionActions release={r} brand={brandId} tenant={tenant} disabled={offline || busy} limited={!!limit} onChanged={onDone} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <RoleNote reason={reg.releases.length ? limit : null} testId="w21-limit" />
        <p className="muted">
          Before a version can be approved: {reg.gates.join("; ")}.
        </p>
        {error && <Notice tone="bad">{error}</Notice>}
        {done && (
          <Notice tone="ok">
            The version was taken back. From the next piece on the AI follows <code>{done.rolled_back_to}</code> again.{" "}
            {done.held ? `${done.held} ${done.held === 1 ? "piece" : "pieces"} written with it ${done.held === 1 ? "was" : "were"} approved and not published: held until a person approves again.` : "No approved piece that is not published was written with it."}
          </Notice>
        )}
      </div>
      {target && (
        <ConfirmDialog
          title="Take back an approved version"
          confirmLabel="Roll back"
          confirmTone="danger"
          busy={busy}
          onConfirm={rollback}
          onCancel={() => setTarget(null)}
        >
          <p>From the next piece on the AI follows the version before this one again. A piece written with it that is approved but not published is held and needs a new approval; a published one stays public. Each piece keeps naming the version it was made with. Your name and reason are recorded.</p>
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

function Registry({ mode, name, brandId, tenant, roleId, capabilityId, tick, onDone }: { mode: ApiMode; tick: number; name: string; brandId: string; tenant: string | null; roleId: string; capabilityId: string; onDone: () => void }) {
  const load = useCallback(() => sandboxApi.promptRegistry(brandId, roleId, capabilityId, tenant), [brandId, roleId, capabilityId, tenant]);
  const reg = useConsoleResource<PromptRegistryOut>(mode, load, MOCK_PROMPT_REGISTRY);
  const { refresh } = reg;
  useEffect(() => {
    if (tick) refresh();
  }, [tick, refresh]);
  if (reg.state.status === "error" && reg.state.error) return <ConnectionError error={reg.state.error} onRetry={reg.retry} />;
  if (!reg.state.data) return <LoadingState label="Loading the versions…" rows={1} />;
  return (
    <RegistryCard
      reg={reg.state.data}
      name={name}
      brandId={brandId}
      tenant={tenant}
      offline={mode === "offline-demo"}
      onDone={onDone}
    />
  );
}

export function PromptsView({ mode }: { mode: ApiMode }) {
  const scope = useWorkspaceScope(mode);
  if (mode !== "offline-demo" && !scope.settled && scope.ctx.state.status !== "error")
    return (
      <>
        <Header />
        <LoadingState label="Loading your memberships…" rows={1} />
      </>
    );
  if (mode === "offline-demo" || !scope.admin) return <Instructions mode={mode} />;
  return (  // an administrator of the platform chooses the client and the brand first
    <>
      {scope.tenantId && scope.brandId ? (
        <Instructions key={`${scope.tenantId}|${scope.brandId}`} mode={mode} of={{ brand: scope.brandId, tenant: scope.tenantId }} picker={<ScopeBar scope={scope} testId="prompts-scope" />} />
      ) : (
        <>
          <Header />
          <ScopeBar scope={scope} testId="prompts-scope" />
          <NoBrandInScope scope={scope} testId="prompts-no-brand" />
        </>
      )}
    </>
  );
}

function Instructions({ mode, of, picker }: { mode: ApiMode; of?: { brand: string; tenant: string }; picker?: ReactNode }) {
  const offline = mode === "offline-demo";
  const actorId = useActor(mode);
  const brands = useConsoleResource<BrandList>(mode, sandboxApi.brands, MOCK_WORKFLOW_BRANDS);
  const [chosen, setChosen] = useState("");
  const brand = of?.brand ?? pickBrand(brands.state.data?.items, chosen);
  const tenant = of?.tenant ?? null;
  const load = useCallback(
    () => (brand ? sandboxApi.promptOptimizations(brand, tenant) : Promise.resolve<PromptOptimizationList>({ items: [], next_cursor: null, synthetic: true })),
    [brand, tenant],
  );
  const runs = useConsoleResource<PromptOptimizationList>(mode, load, MOCK_PROMPT_OPTIMIZATIONS);
  const loadTargets = useCallback(() => (brand ? sandboxApi.promptTargets(brand, tenant) : Promise.resolve<PromptTargetList>({ items: [], synthetic: true })), [brand, tenant]);
  const targets = useConsoleResource<PromptTargetList>(mode, loadTargets, MOCK_PROMPT_TARGETS);
  const [open, setOpen] = useState("");
  const [tick, setTick] = useState(0);
  const retryAll = useRetryAll(brands.retry, runs.retry, targets.retry);
  const failed = [brands, runs, targets].find((x) => x.state.status === "error");
  if (failed?.state.error) {
    return (
      <>
        <Header />
        <ConnectionError error={failed.state.error} onRetry={retryAll} />
      </>
    );
  }
  if (!brands.state.data || !runs.state.data || !targets.state.data) {
    return (
      <>
        <Header />
        <LoadingState label="Loading the instructions…" rows={3} kpis={3} />
      </>
    );
  }
  const items = runs.state.data.items;
  const known = targets.state.data.items;
  const nameOf = (role?: string | null, cap?: string | null) => targetTitle(known.find((t) => t.role_id === role && t.capability_id === cap), "Another instruction");
  const worked = items.filter((i) => i.target_role_id && i.target_capability_id).map((i) => `${i.target_role_id}/${i.target_capability_id}`);
  const shown = Array.from(new Set([...(open ? [open] : []), ...worked]));
  const refreshAll = () => {
    runs.refresh();
    targets.refresh();
    setTick((n) => n + 1);
  };
  const pending = items.filter((i) => i.approval_id && (!i.approval_decision || i.approval_decision === "PENDING")).length;
  return (
    <>
      <Header onRefresh={offline ? undefined : refreshAll} />
      <div className="stack">
        {offline && <OfflineSampleNotice what="proposals for instructions" />}
        {picker}
        {!of && brands.state.data.items.length > 1 && (
          <div className="field">
            <label htmlFor="w21-brand">Brand</label>
            <select id="w21-brand" className="select" value={brand} onChange={(e) => setChosen(e.target.value)}>
              {brands.state.data.items.map((b) => <option key={b.brand_id} value={b.brand_id}>{b.name ?? b.brand_id}</option>)}
            </select>
          </div>
        )}
        <div className="grid grid-kpi">
          <KpiCard label="Proposals" value={items.length} note="For this brand" icon="refresh" />
          <KpiCard label="Waiting for a decision" value={pending} note="Another person decides in Approvals" icon="clock" tone={pending ? "amber" : ""} testId="kpi-w21-pending" />
          <KpiCard label="Stopped" value={items.filter((i) => i.status === "HELD").length} note="Data not allowed, something got worse, or a fixed rule was touched" icon="ban" />
        </div>
        {!offline && brand ? <PromptStudio key={brand} mode={mode} brand={brand} tenant={tenant} targets={known} onSent={refreshAll} /> : null}
        {!offline && brand ? <PromptTrials key={`trials-${brand}`} mode={mode} brand={brand} tenant={tenant} tick={tick} onChanged={refreshAll} /> : null}
        <Targets items={known} chosen={open} onChoose={setOpen} />
        {!offline && brand && open ? <VersionPieces key={`${brand}-${open}`} mode={mode} brand={brand} tenant={tenant} roleId={open.split("/")[0] ?? ""} capabilityId={open.split("/")[1] ?? ""} /> : null}
        {shown.map((t) => {
          const [roleId, capabilityId] = t.split("/");
          return <Registry key={`${brand}-${t}`} mode={mode} name={nameOf(roleId, capabilityId)} brandId={brand} tenant={tenant} roleId={roleId} capabilityId={capabilityId} tick={tick} onDone={refreshAll} />;
        })}
        {of ? null : <PromptOptimizationForm brandId={brand} offline={offline} actorId={actorId} targets={known} onDone={refreshAll} />}
        {items.length === 0 ? (
          <EmptyState icon="refresh" title="No proposal yet" testId="w21-empty">
            A proposal starts with a draft above that was tested and sent.
          </EmptyState>
        ) : (
          items.map((o) => <OptimizationDetail key={o.execution_id} o={o} name={nameOf(o.target_role_id, o.target_capability_id)} />)
        )}
      </div>
    </>
  );
}
