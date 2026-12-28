"use client";

/**
 * Home lane B (2026-12-21): presenter (avatar) video segment panel for Content Studio (W08 long-form 16:9 and W09
 * Shorts 9:16, HeyGen pilot A19 C052). Connected Sandbox Mode only. Everything shown comes from the backend:
 * readiness/consent state, the avatar/voice catalog (human-cached HeyGen catalog, or the labelled synthetic mock
 * catalog for the mock provider) with per-avatar consent state, the cost estimate per clip and per video BEFORE
 * submission, the durable job (state, failure, hold reason), preview/download links for stored hashes (unknown
 * stays unknown). The mock path produces a SYNTHETIC placeholder clip; HeyGen stays held/refused until consent and
 * every human activation record exist. Nothing here publishes or approves anything.
 */
import { useCallback, useId, useState } from "react";
import { SandboxApiError } from "../../lib/sandbox-client";
import { useClientAudience } from "../../lib/use-audience";
import { useSandbox } from "../../lib/use-sandbox";
import {
  MAX_SCRIPT_CHARS,
  avatarLabel,
  costText,
  estimateText,
  jobLinks,
  jobView,
  presenterApi,
  presenterBody,
  presenterDraftErrors,
  selectionProblem,
  workflowShape,
  type PresenterCatalog,
  type PresenterDraft,
  type PresenterEstimate,
  type PresenterJob,
  type PresenterReadiness,
  type PresenterVideoResponse,
} from "../../lib/presenter-client";
import { MediaBadge } from "../m44/MediaBadge";
import { SyntheticLabel } from "../SyntheticLabel";
import { EmptyState, LoadingState, Notice, StatusBadge } from "../ui/primitives";

function newKey(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `k-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function errText(e: unknown): string {
  if (e instanceof SandboxApiError) return `${e.errorCode}: ${e.message}`;
  return e instanceof Error ? e.message : String(e);
}

function JobCard({ brandId, job, onCancel, busy }: { brandId: string; job: PresenterJob; onCancel?: (id: string) => void; busy?: boolean }) {
  const v = jobView(job);
  const forClient = useClientAudience(); // the amount of one clip stays with the platform
  const links = jobLinks(brandId, job);
  return (
    <div className="stack" data-testid="presenter-job" data-state={job.state}>
      <div className="row">
        <StatusBadge value={job.state} label={v.label} />
        <MediaBadge of={job} />
        <span className="small muted">{job.provider_id} · attempt {job.attempt} · bound {job.bound_seconds}s</span>
      </div>
      <Notice tone={v.tone === "info" ? "info" : v.tone}>
        <span data-testid="presenter-job-detail">{v.detail}</span>
      </Notice>
      {links.preview ? (
        <video src={links.preview} controls preload="metadata" poster={links.thumbnail ?? undefined} style={{ maxWidth: "100%", maxHeight: 280 }} data-testid="presenter-preview" />
      ) : (
        <span className="small muted" data-testid="presenter-no-preview">No stored video for this job.</span>
      )}
      <div className="row small">
        {links.download && <a href={links.download} download={job.synthetic ? "TEST-FIXTURE_presenter.mp4" : true} data-testid="presenter-download">Download MP4</a>}
        {links.captions && <a href={links.captions} download data-testid="presenter-captions">Captions (SRT)</a>}
        {links.thumbnail && <a href={links.thumbnail} target="_blank" rel="noreferrer" data-testid="presenter-thumbnail">Thumbnail</a>}
      </div>
      {forClient ? null : <span className="small muted" data-testid="presenter-cost">Cost bound: {costText(job.cost_bound_microcredits ?? null, job.synthetic)}</span>}
      <span className="small muted">Rights {job.rights_status} · publish {job.publish_status}{job.provider_video_id ? ` · provider id ${job.provider_video_id}` : ""}</span>
      {job.warnings.length > 0 && <span className="small muted" data-testid="presenter-warnings">{job.warnings.join(" · ")}</span>}
      {onCancel && v.cancellable && (
        <button type="button" className="btn" onClick={() => onCancel(job.job_id)} disabled={busy} data-testid="presenter-cancel">
          Cancel
        </button>
      )}
    </div>
  );
}

function Readiness({ r }: { r: PresenterReadiness }) {
  return (
    <div className="stack" data-testid="presenter-readiness">
      <span className="small">
        Real execution {r.real_execution_enabled ? "enabled" : "OFF"} {r.service_decision ? ` · HeyGen decision ${r.service_decision}` : ""} · rate{" "}
        {r.rate_configured ? "configured" : "PENDING_OWNER"} · renderer {r.renderer_available ? "available" : "unavailable"} · consent registry {r.consent_registry}
      </span>
      {r.consents.length === 0 ? (
        <span className="small muted" data-testid="presenter-no-consent">No avatar consent is recorded. A real presenter video waits for it; a simulated one needs none.</span>
      ) : (
        <ul className="small" data-testid="presenter-consents">
          {r.consents.map((c) => (
            <li key={c.avatar_id}>
              {c.avatar_id} ({c.subject}) · voices {c.voice_ids.join(", ")} · uses {c.allowed_uses.join(", ")} · until {c.expires_on} · {c.in_force && c.covers_brand ? "in force for this brand" : "NOT usable for this brand"}
            </li>
          ))}
        </ul>
      )}
      {r.blockers.length > 0 && (
        <details>
          <summary className="small">HeyGen blockers ({r.blockers.length})</summary>
          <ul className="small" data-testid="presenter-blockers">
            {r.blockers.map((b) => <li key={b}>{b}</li>)}
          </ul>
        </details>
      )}
    </div>
  );
}

export function PresenterVideoPanel({ brandId }: { brandId: string }) {
  const ids = { provider: useId(), script: useId(), avatar: useId(), voice: useId(), workflow: useId(), variant: useId() };
  const readinessLoader = useCallback(() => presenterApi.readiness(brandId), [brandId]);
  const jobsLoader = useCallback(() => presenterApi.jobs(brandId).then((d) => d.items), [brandId]);
  const readiness = useSandbox<PresenterReadiness>("connected-sandbox", readinessLoader);
  const jobs = useSandbox<PresenterJob[]>("connected-sandbox", jobsLoader);
  const [draft, setDraft] = useState<Omit<PresenterDraft, "brandId">>({ provider: "mock", workflow: "W08", script: "", avatarId: "mock-avatar", voiceId: "mock-voice", variant: 0, retry: false });
  const use = workflowShape(draft.workflow).use;
  const source = draft.provider === "mock" ? "mock" : "heygen";
  const catalogLoader = useCallback(() => presenterApi.catalog(brandId, source, use), [brandId, source, use]);
  const catalog = useSandbox<PresenterCatalog>("connected-sandbox", catalogLoader);
  const cat = catalog.state.status === "ok" ? catalog.state.data : null;
  const [estimate, setEstimate] = useState<PresenterEstimate | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<PresenterVideoResponse | null>(null);

  const { refresh: refreshReadiness } = readiness;
  const { refresh: refreshJobs, retry: retryJobs } = jobs;
  const reload = useCallback(() => {
    refreshReadiness();
    refreshJobs();
  }, [refreshReadiness, refreshJobs]);

  const full: PresenterDraft = { ...draft, brandId };
  const blocked = selectionProblem(cat, draft.avatarId, draft.voiceId);
  const problems = presenterDraftErrors(full);
  const avatar = cat?.avatars.find((a) => a.avatar_id === draft.avatarId) ?? null;
  const voices = (cat?.voices ?? []).filter((v) => avatar?.approved_voice_ids.includes(v.voice_id));

  async function runEstimate() {
    if (!draft.script.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      setEstimate(await presenterApi.estimate({ brand_id: brandId, provider_id: draft.provider, script: draft.script, max_clips: draft.workflow === "W09" ? 1 : 3 }, newKey()));
    } catch (err) {
      setEstimate(null);
      setError(errText(err));
    } finally {
      setBusy(false);
    }
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (problems.length > 0 || blocked || busy) return;
    setBusy(true);
    setError(null);
    try {
      setResult(await presenterApi.submit(presenterBody(full, `studio-${newKey().slice(0, 8)}`), newKey()));
      reload();
    } catch (err) {
      setResult(null);
      setError(errText(err));
    } finally {
      setBusy(false);
    }
  }

  async function cancel(jobId: string) {
    setBusy(true);
    setError(null);
    try {
      await presenterApi.cancel(brandId, jobId, newKey());
      reload();
    } catch (err) {
      setError(errText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card" data-testid="presenter-panel">
      <div className="card-head">
        <div>
          <h2>Presenter video</h2>
          <p>
            One clip with the presenter. A simulated one is a <SyntheticLabel /> placeholder; HeyGen needs recorded consent and every
            human activation record (paid execution is OFF).
          </p>
        </div>
      </div>
      {readiness.state.status === "loading" && <LoadingState label="Loading presenter readiness…" rows={1} />}
      {readiness.state.status === "error" && (
        <div role="alert" data-testid="presenter-readiness-error">
          <Notice tone="bad">Readiness unavailable: {readiness.state.error?.error_code}: {readiness.state.error?.message}</Notice>
        </div>
      )}
      {readiness.state.status === "ok" && readiness.state.data && <Readiness r={readiness.state.data} />}

      <form onSubmit={submit} className="form-grid" data-testid="presenter-form">
        <div className="field">
          <label htmlFor={ids.provider}>Provider</label>
          <select id={ids.provider} className="select" value={draft.provider} disabled={busy}
            onChange={(e) => {
              const provider = e.target.value as "mock" | "heygen";
              setDraft((d) => ({ ...d, provider, ...(provider === "mock" ? { avatarId: "mock-avatar", voiceId: "mock-voice" } : { avatarId: "", voiceId: "" }) }));
              setEstimate(null);
            }}>
            <option value="mock">Simulated (test placeholder, no spend)</option>
            <option value="heygen">HeyGen (gated: consent + activation records)</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor={ids.workflow}>Format</label>
          <select id={ids.workflow} className="select" value={draft.workflow} disabled={busy} data-testid="presenter-workflow"
            onChange={(e) => { setDraft((d) => ({ ...d, workflow: e.target.value as "W08" | "W09" })); setEstimate(null); }}>
            <option value="W08">Long video · 16:9 · introduction</option>
            <option value="W09">Short · 9:16 · presenter</option>
          </select>
        </div>
        <div className="field span-2" data-testid="presenter-catalog" data-state={cat?.state ?? catalog.state.status}>
          <span className="small">
            Catalog: {cat ? `${cat.state} (${cat.source})` : catalog.state.status}
            {cat?.synthetic && <> <SyntheticLabel /></>}
          </span>
          {cat && <span className="small muted" data-testid="presenter-catalog-note">{cat.note}</span>}
          {catalog.state.status === "error" && (
            <span className="small" role="alert" data-testid="presenter-catalog-error">Catalog unavailable: {catalog.state.error?.error_code}: {catalog.state.error?.message}</span>
          )}
        </div>
        <div className="field">
          <label htmlFor={ids.avatar}>Avatar</label>
          <select id={ids.avatar} className="select" value={draft.avatarId} disabled={busy || !cat || cat.avatars.length === 0} data-testid="presenter-avatar"
            onChange={(e) => {
              const a = cat?.avatars.find((x) => x.avatar_id === e.target.value);
              setDraft((d) => ({ ...d, avatarId: e.target.value, voiceId: a?.approved_voice_ids[0] ?? "" }));
            }}>
            <option value="">{cat && cat.avatars.length === 0 ? "No avatars in the catalog" : "Choose an avatar"}</option>
            {(cat?.avatars ?? []).map((a) => (
              <option key={a.avatar_id} value={a.avatar_id}>{avatarLabel(a)}</option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={ids.voice}>Voice (approved for this avatar)</label>
          <select id={ids.voice} className="select" value={draft.voiceId} disabled={busy || voices.length === 0} data-testid="presenter-voice"
            onChange={(e) => setDraft((d) => ({ ...d, voiceId: e.target.value }))}>
            <option value="">{voices.length === 0 ? "No approved voice" : "Choose a voice"}</option>
            {voices.map((v) => (
              <option key={v.voice_id} value={v.voice_id}>{v.name || v.voice_id}{v.locale ? ` · ${v.locale}` : ""}</option>
            ))}
          </select>
        </div>
        {blocked && (draft.avatarId || draft.provider === "heygen") && (
          <div className="span-2" data-testid="presenter-blocked">
            <Notice tone="warn">{blocked}</Notice>
          </div>
        )}
        <div className="field span-2">
          <label htmlFor={ids.script}>Presenter script</label>
          <textarea id={ids.script} className="textarea" maxLength={MAX_SCRIPT_CHARS} value={draft.script} disabled={busy} data-testid="presenter-script"
            placeholder="Short educational intro. Test content only: no client data." onChange={(e) => setDraft((d) => ({ ...d, script: e.target.value }))} />
          <span className="field-hint">{draft.script.length} / {MAX_SCRIPT_CHARS} characters. The same script, avatar, voice and settings return the first result (no second billable render).</span>
        </div>
        <div className="field">
          <label htmlFor={ids.variant}>Variant (re-take)</label>
          <input id={ids.variant} className="input" type="number" min={0} max={99} value={draft.variant} disabled={busy} onChange={(e) => setDraft((d) => ({ ...d, variant: Number(e.target.value) }))} />
        </div>
        <div className="field">
          <label>
            <input type="checkbox" checked={draft.retry} disabled={busy} onChange={(e) => setDraft((d) => ({ ...d, retry: e.target.checked }))} /> Retry after a failed render
          </label>
        </div>
        {problems.length > 0 && draft.script.length > 0 && (
          <ul className="small span-2" data-testid="presenter-draft-errors">
            {problems.map((p) => <li key={p}>{p}</li>)}
          </ul>
        )}
        <div className="span-2 row">
          <button type="button" className="btn" onClick={runEstimate} disabled={busy || !draft.script.trim()} data-testid="presenter-estimate">
            Estimate cost
          </button>
          <button type="submit" className="btn btn-primary" disabled={busy || problems.length > 0 || Boolean(blocked) || !brandId} data-testid="presenter-submit">
            {busy ? "Working…" : "Create presenter segment"}
          </button>
        </div>
        {estimate && (
          <div className="span-2 stack" data-testid="presenter-estimate-result">
            <span className="small">Cost before submission: {estimateText(estimate)}</span>
            <span className="small muted">
              Spend limits {estimate.spend_limits.state}
              {estimate.within_limits === null || estimate.within_limits === undefined ? "" : estimate.within_limits ? " · within limits" : " · EXCEEDS limits"} · nothing sent
            </span>
            {estimate.blockers.length > 0 && (
              <ul className="small" data-testid="presenter-estimate-blockers">
                {estimate.blockers.map((b) => <li key={b}>{b}</li>)}
              </ul>
            )}
          </div>
        )}
      </form>

      {error && (
        <div role="alert" data-testid="presenter-error">
          <Notice tone="bad">{error}</Notice>
        </div>
      )}
      {result && (
        <div className="stack" data-testid="presenter-result">
          <span className="small">
            {result.decision} · {result.presented_as}
            {result.duplicate ? " · duplicate (first result)" : ""}
          </span>
          <span className="small muted">Estimated cost bound: {costText(result.cost_bound_microcredits ?? null, result.synthetic && (result.job?.synthetic ?? true), result.cost_note)}</span>
          {result.job ? <JobCard brandId={brandId} job={result.job} /> : <span className="small muted">No job was created (prepared only).</span>}
        </div>
      )}

      <h3 className="small">Recent presenter jobs</h3>
      {jobs.state.status === "loading" && <LoadingState label="Loading presenter jobs…" rows={1} />}
      {jobs.state.status === "error" && (
        <div role="alert" data-testid="presenter-jobs-error">
          <Notice tone="bad">Jobs unavailable: {jobs.state.error?.error_code}: {jobs.state.error?.message}</Notice>
          <button type="button" className="btn" onClick={retryJobs}>Retry</button>
        </div>
      )}
      {jobs.state.status === "ok" && jobs.state.data &&
        (jobs.state.data.length === 0 ? (
          <EmptyState icon="inbox" title="No presenter jobs yet" testId="presenter-jobs-empty" />
        ) : (
          <ul className="list" data-testid="presenter-jobs">
            {jobs.state.data.slice(0, 10).map((j) => (
              <li key={j.job_id}>
                <JobCard brandId={brandId} job={j} onCancel={cancel} busy={busy} />
              </li>
            ))}
          </ul>
        ))}
    </section>
  );
}
