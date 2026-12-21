"use client";

import Link from "next/link";
import { useEffect, useId, useMemo, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import type {
  BrandList,
  ChannelList,
  ContentRequestList,
  ContentRequestOut,
  ContextResponse,
} from "../../contracts/generated";
import { SyntheticLabel } from "../SyntheticLabel";
import { ConnectionError } from "../ConnectionError";
import { SandboxApiError, sandboxApi } from "../../lib/sandbox-client";
import { useRetryAll, useSandbox } from "../../lib/use-sandbox";
import { formatTimeUtc, formatUtc, humanize, platformLabel, shortId } from "../../lib/format";
import { countText } from "../../lib/reported";
import { Icon } from "../ui/Icon";
import { EmptyState, LoadingState, Notice, PageHeader, StatusBadge } from "../ui/primitives";
import { CreativePackage, isCreativeMedia } from "./CreativePackage";
import { BrainExecutionLoader } from "./BrainExecutionDetail";
import { PresenterVideoPanel } from "./PresenterVideoPanel"; // home lane B: W08 presenter segment (HeyGen pilot)

/** Format options offered per planning-scope platform. The backend records the value with the request. */
const FORMATS: Record<string, { value: string; label: string }[]> = {
  whatsapp: [
    { value: "text_post", label: "Text post" },
    { value: "broadcast_message", label: "Broadcast message" },
    { value: "status_update", label: "Status update" },
    { value: "static_post", label: "Static image post (W10 spec)" },
    { value: "carousel", label: "Carousel / image sequence (W10 spec)" },
  ],
  youtube: [
    { value: "short_script", label: "Short video script" },
    { value: "video_description", label: "Video description" },
    { value: "community_post", label: "Community post" },
    { value: "long_video", label: "Long-form video (W08 spec)" },
    { value: "static_post", label: "Static image post (W10 spec)" },
    { value: "carousel", label: "Multi-image post (W10 spec)" },
  ],
};

/** Execution engines. The legacy sandbox workflow stays the default; Central Brain V1 is opt-in. */
const ENGINES = [
  { value: "sandbox_workflow", label: "Sandbox workflow (default)" },
  { value: "central_brain", label: "Central Brain V1 (deterministic routing)" },
] as const;
type Engine = (typeof ENGINES)[number]["value"];

function newKey(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `k-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function Header() {
  return (
    <PageHeader
      eyebrow="Create"
      title="Content Studio"
      subtitle={
        <>
          Brief a draft, run it through the sandbox workflow (spend reservation → mock AI generation → approval request) and
          review the result. Drafts come from the mock provider and are <SyntheticLabel />.
        </>
      }
    />
  );
}

function StepIcon({ status }: { status: string }) {
  const s = status.toUpperCase();
  if (s === "COMPLETED") return <span className="step-icon ok"><Icon name="check" size={14} /></span>;
  if (s === "FAILED" || s === "DENIED") return <span className="step-icon bad"><Icon name="x" size={14} /></span>;
  return <span className="step-icon wait"><Icon name="clock" size={14} /></span>;
}

type ShortMedia = {
  format?: string;
  profile?: string;
  version?: number;
  chapters?: { chapter_id: string; title: string; at_s: number; timestamp: string }[];
  merged_chapters?: string[];
  duration_s?: number;
  shots?: number;
  caption_cues?: number;
  cover_headline?: string | null;
  hashtags?: string[];
  assets?: Record<string, string>;
  srt?: string;
  rendered?: boolean;
};

/** W09 short / W08 long-form video package: planned specs only. Nothing is rendered, voiced or uploaded. */
function ShortPackage({ media }: { media: ShortMedia }) {
  const long = (media.format ?? "").startsWith("long-form");
  return (
    <div data-testid={long ? "studio-long-package" : "studio-short-package"}>
      <div className="row" style={{ marginBottom: "0.4rem" }}>
        <span className="field-label">
          {long ? `Long-form video package · version ${media.version ?? 1}` : "Short-video package"} · manifest only, not rendered
        </span>
        <SyntheticLabel />
      </div>
      <div className="grid grid-2">
        <ul className="small stack" style={{ gap: "0.25rem", listStyle: "none", padding: 0, margin: 0 }}>
          <li>Profile <span className="mono">{media.profile ?? "—"}</span></li>
          <li>Planned duration {media.duration_s ?? "—"} s · {countText(media.shots)} shots · {countText(media.caption_cues)} caption cues</li>
          <li>Cover headline “{media.cover_headline ?? "—"}”</li>
          <li>Hashtags {(media.hashtags ?? []).join(" ") || "—"}</li>
        </ul>
        <ul className="small stack" style={{ gap: "0.25rem", listStyle: "none", padding: 0, margin: 0 }}>
          {Object.entries(media.assets ?? {}).map(([k, h]) => (
            <li key={k}>
              {humanize(k)} <span className="mono">{shortId(h, 16)}</span>
            </li>
          ))}
        </ul>
      </div>
      {long && (media.chapters ?? []).length > 0 && (
        <div className="mt-1">
          <div className="field-label">Chapters (description list)</div>
          <ol className="small mono" style={{ margin: "0.25rem 0 0", paddingLeft: "1.2rem" }} data-testid="studio-chapters">
            {(media.chapters ?? []).map((c) => (
              <li key={c.chapter_id}>
                {c.timestamp} {c.title}
              </li>
            ))}
          </ol>
          {(media.merged_chapters ?? []).length > 0 && (
            <p className="small muted" style={{ margin: "0.25rem 0 0" }}>
              Merged into a neighbouring chapter (too short to stand alone): {(media.merged_chapters ?? []).join(", ")}
            </p>
          )}
        </div>
      )}
      {media.srt && (
        <details className="mt-1">
          <summary className="small muted" style={{ cursor: "pointer" }}>Timed captions (SRT)</summary>
          <div className="draft mt-1" style={{ maxHeight: 220 }} data-testid="studio-srt">{media.srt}</div>
        </details>
      )}
    </div>
  );
}

/** Central Brain plan, step outcomes and held reasons for this request (GET /sandbox/v1/brain/executions/{id}). */
function BrainPlanSection({ executionId }: { executionId: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="stack" data-testid="studio-brain-plan">
      <div className="row">
        <span className="field-label grow">Central Brain plan &amp; step outcomes</span>
        <button type="button" className="btn btn-sm" aria-expanded={open} onClick={() => setOpen((o) => !o)} data-testid="studio-brain-plan-toggle">
          {open ? "Hide plan" : "Show plan"}
        </button>
        <Link className="btn btn-sm" href="/runs">
          Track in Workflow Runs
        </Link>
      </div>
      {open && <BrainExecutionLoader executionId={executionId} />}
    </div>
  );
}

function ResultPanel({ req }: { req: ContentRequestOut }) {
  const proposal = req.optimization_proposal as { summary?: string } | null;
  const claim = req.claim_check as { status?: string; note?: string; regulated_property?: boolean } | null;
  const brain = req.engine === "central_brain";
  const creative = isCreativeMedia(req.media) ? req.media : null;
  const media = creative ? null : ((req.media ?? null) as ShortMedia | null);
  const specWf = req.spec_workflow_id ?? "—";
  return (
    <section className="card" data-testid="studio-result">
      <div className="card-head">
        <div>
          <h2>Generated draft</h2>
          <p>
            {platformLabel(req.platform)} · {humanize(req.format)} · request <span className="mono">{shortId(req.request_id)}</span> ·{" "}
            {formatUtc(req.created_at)}
          </p>
        </div>
        <StatusBadge value={req.status} />
      </div>
      <div className="card-body stack">
        <div className="grid grid-2">
          <div>
            <div className="field-label" style={{ marginBottom: "0.5rem" }}>Workflow execution</div>
            {req.steps.length === 0 && (
              <p className="small muted" data-testid="studio-steps-empty">
                No workflow steps reported for this request.
              </p>
            )}
            <ol className="steps" data-testid="studio-steps">
              {req.steps.map((s) => (
                <li key={s.step} className="step">
                  <StepIcon status={s.status} />
                  <div>
                    <div className="step-name">{humanize(s.step)}</div>
                    <div className="step-meta">
                      {s.agent_role} · {s.finished_at ? formatTimeUtc(s.finished_at) : s.started_at ? `started ${formatTimeUtc(s.started_at)}` : "waiting"}
                      {s.error_code ? ` · ${s.error_code}` : ""}
                    </div>
                  </div>
                  <StatusBadge value={s.status} />
                </li>
              ))}
            </ol>
            <p className="small muted mt-1">
              Workflow <span className="mono">{shortId(req.workflow_id, 28)}</span>
            </p>
            <p className="small muted mt-1" data-testid="studio-cost">
              {/* as reported in the request's metrics; synthetic mock units, never money */}
              Cost: {(() => {
                const u = req.metrics?.units_reserved;
                return typeof u === "number" ? `${u} synthetic unit(s) reserved (mock provider, not billed)` : `units reserved ${countText(null)}`;
              })()}
            </p>
            {brain && (
              <p className="small muted mt-1" data-testid="studio-brain-info">
                Central Brain execution <span className="mono">{shortId(req.brain_execution_id ?? "", 28)}</span> · spec
                workflow {specWf} · deterministic routing (no LLM reasoning) ·{" "}
                {specWf === "W09" || specWf === "W08"
                  ? "media is planned, not rendered; nothing is uploaded"
                  : specWf === "W10"
                    ? "images are specified, not rendered or generated; nothing is uploaded"
                    : "publish and community steps are not reached"}
              </p>
            )}
          </div>
          <div className="stack">
            <div>
              <div className="field-label" style={{ marginBottom: "0.4rem" }}>Approval</div>
              {req.approval ? (
                <Notice tone="warn" icon="approvals">
                  Submitted to the approval queue automatically ·{" "}
                  <StatusBadge value={req.approval.status} />{" "}
                  <Link href="/approvals">Open Approvals →</Link>
                </Notice>
              ) : (
                <Notice tone="bad">No approval was requested for this run.</Notice>
              )}
            </div>
            {claim && (
              <div>
                <div className="field-label" style={{ marginBottom: "0.4rem" }}>Claim check</div>
                <p className="small">
                  <StatusBadge value={claim.status ?? "unknown"} /> {claim.regulated_property ? "· regulated property" : ""}
                </p>
                {claim.note && <p className="small muted mt-1">{claim.note}</p>}
              </div>
            )}
            {proposal?.summary && (
              <div>
                <div className="field-label" style={{ marginBottom: "0.4rem" }}>Optimization proposal (preview)</div>
                <p className="small">{proposal.summary}</p>
              </div>
            )}
          </div>
        </div>
        {brain && req.brain_execution_id && <BrainPlanSection executionId={req.brain_execution_id} />}
        {media && <ShortPackage media={media} />}
        {creative && <CreativePackage media={creative} />}
        <div>
          <div className="row" style={{ marginBottom: "0.4rem" }}>
            <span className="field-label">Draft preview</span>
            <SyntheticLabel />
          </div>
          <div className="draft" data-testid="studio-draft">{req.draft ?? "(the workflow returned no draft text)"}</div>
        </div>
        <details>
          <summary className="small muted" style={{ cursor: "pointer" }}>Brief sent</summary>
          <div className="draft mt-1" style={{ maxHeight: 180 }}>{req.brief}</div>
        </details>
      </div>
    </section>
  );
}

function ConnectedStudio() {
  const brands = useSandbox<BrandList>("connected-sandbox", sandboxApi.brands);
  const channels = useSandbox<ChannelList>("connected-sandbox", sandboxApi.channels);
  const ctx = useSandbox<ContextResponse>("connected-sandbox", sandboxApi.context);
  const history = useSandbox<ContentRequestList>("connected-sandbox", sandboxApi.contentRequests);
  const retryAll = useRetryAll(brands.retry, channels.retry, ctx.retry, history.retry);
  const ids = { brand: useId(), prop: useId(), channel: useId(), format: useId(), engine: useId(), topic: useId(), brief: useId() };

  const [brandId, setBrandId] = useState("");
  const [propertyId, setPropertyId] = useState("");
  const [channelId, setChannelId] = useState("");
  const [format, setFormat] = useState("");
  const [engine, setEngine] = useState<Engine>("sandbox_workflow");
  const [topic, setTopic] = useState("");
  const [brief, setBrief] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ContentRequestOut | null>(null);
  const [viewing, setViewing] = useState<string | null>(null);
  const { refresh: refreshHistory } = history;

  const brandList = brands.state.data?.items ?? [];
  const effectiveBrand = brandId || brandList[0]?.brand_id || "";
  const scopeChannels = useMemo(
    () => (channels.state.data?.items ?? []).filter((c) => c.brand_id === effectiveBrand && c.planning_scope && (c.platform === "whatsapp" || c.platform === "youtube")),
    [channels.state.data, effectiveBrand],
  );
  const disabledCount = (channels.state.data?.items ?? []).filter((c) => c.brand_id === effectiveBrand && !c.planning_scope).length;
  const effectiveChannel = scopeChannels.find((c) => c.channel_id === channelId) ?? scopeChannels[0] ?? null;
  const platform = effectiveChannel?.platform ?? "";
  const formats = FORMATS[platform] ?? [];
  const effectiveFormat = formats.find((f) => f.value === format)?.value ?? formats[0]?.value ?? "";
  const properties = (ctx.state.data?.scopes ?? []).filter((s) => s.brand_id === effectiveBrand && s.property_id).map((s) => s.property_id as string);

  // Load a past request when the operator picks one from the history list.
  useEffect(() => {
    if (!viewing) return;
    let cancelled = false;
    sandboxApi.contentRequest(viewing).then(
      (r) => {
        if (!cancelled) setResult(r);
      },
      (e: unknown) => {
        if (!cancelled) setError(e instanceof SandboxApiError ? `${e.message} (${e.errorCode})` : "Could not load the request.");
      },
    );
    return () => {
      cancelled = true;
    };
  }, [viewing]);

  const composedBrief = useMemo(() => {
    const t = topic.trim();
    const b = brief.trim();
    return [t ? `Topic: ${t}` : "", b].filter(Boolean).join("\n\n");
  }, [topic, brief]);

  async function generate() {
    if (!effectiveChannel || !effectiveBrand || !effectiveFormat || !composedBrief) return;
    setBusy(true);
    setError(null);
    setResult(null);
    setViewing(null);
    try {
      const created = await sandboxApi.createContentRequest(
        {
          brand_id: effectiveBrand,
          property_id: propertyId || null,
          platform: effectiveChannel.platform,
          channel_id: effectiveChannel.channel_id,
          format: effectiveFormat,
          brief: composedBrief,
          engine,
        },
        newKey(),
      );
      const full = await sandboxApi.contentRequest(created.request_id);
      setResult(full);
      refreshHistory();
    } catch (e) {
      setError(e instanceof SandboxApiError ? `${e.message} (${e.errorCode})` : "The content request failed.");
    } finally {
      setBusy(false);
    }
  }

  const failed = [brands, channels, ctx, history].find((s) => s.state.status === "error");
  if (failed?.state.error) {
    return (
      <>
        <Header />
        <ConnectionError error={failed.state.error} onRetry={retryAll} />
      </>
    );
  }
  if (!brands.state.data || !channels.state.data || !ctx.state.data || !history.state.data) {
    return (
      <>
        <Header />
        <LoadingState label="Loading brands and channels from the connected sandbox…" rows={2} />
      </>
    );
  }

  const canSubmit = !busy && !!effectiveChannel && !!effectiveFormat && composedBrief.length > 0 && composedBrief.length <= 4000;
  const past = [...history.state.data.items].sort((a, b) => (a.created_at < b.created_at ? 1 : -1));

  return (
    <>
      <Header />
      <div className="grid grid-main">
        <div className="stack">
          <section className="card">
            <div className="card-head">
              <div>
                <h2>New content request</h2>
                <p>Only channels in the approved planning scope can be selected.</p>
              </div>
              <span className="badge badge-info">Mock AI provider</span>
            </div>
            <form
              className="card-body"
              onSubmit={(e) => {
                e.preventDefault();
                if (canSubmit) void generate();
              }}
            >
              {brandList.length === 0 ? (
                <EmptyState icon="users" title="No brands in scope">The operator scope has no brands to create content for.</EmptyState>
              ) : (
                <div className="form-grid">
                  <div className="field">
                    <label htmlFor={ids.brand}>Brand</label>
                    <select id={ids.brand} className="select" value={effectiveBrand} onChange={(e) => { setBrandId(e.target.value); setChannelId(""); setPropertyId(""); }} disabled={busy}>
                      {brandList.map((b) => (
                        <option key={b.brand_id} value={b.brand_id}>{b.name}</option>
                      ))}
                    </select>
                  </div>
                  <div className="field">
                    <label htmlFor={ids.prop}>Property (optional)</label>
                    <select id={ids.prop} className="select" value={propertyId} onChange={(e) => setPropertyId(e.target.value)} disabled={busy}>
                      <option value="">— none —</option>
                      {properties.map((p) => (
                        <option key={p} value={p}>{p}</option>
                      ))}
                    </select>
                  </div>
                  <div className="field">
                    <label htmlFor={ids.channel}>Authorized channel</label>
                    <select id={ids.channel} className="select" value={effectiveChannel?.channel_id ?? ""} onChange={(e) => { setChannelId(e.target.value); setFormat(""); }} disabled={busy || scopeChannels.length === 0}>
                      {(["whatsapp", "youtube"] as const).map((p) => {
                        const list = scopeChannels.filter((c) => c.platform === p);
                        return list.length ? (
                          <optgroup key={p} label={platformLabel(p)}>
                            {list.map((c) => (
                              <option key={c.channel_id} value={c.channel_id}>{c.label}</option>
                            ))}
                          </optgroup>
                        ) : null;
                      })}
                    </select>
                    <span className="field-hint">{scopeChannels.length} authorized · {disabledCount} disabled channels hidden</span>
                  </div>
                  <div className="field">
                    <label htmlFor={ids.format}>Content format</label>
                    <select id={ids.format} className="select" value={effectiveFormat} onChange={(e) => setFormat(e.target.value)} disabled={busy || formats.length === 0}>
                      {formats.map((f) => (
                        <option key={f.value} value={f.value}>{f.label}</option>
                      ))}
                    </select>
                  </div>
                  <div className="field span-2">
                    <label htmlFor={ids.engine}>Execution engine</label>
                    <select id={ids.engine} className="select" value={engine} onChange={(e) => setEngine(e.target.value as Engine)} disabled={busy} data-testid="engine-select">
                      {ENGINES.map((en) => (
                        <option key={en.value} value={en.value}>{en.label}</option>
                      ))}
                    </select>
                    <span className="field-hint">
                      {engine === "central_brain"
                        ? effectiveFormat === "static_post" || effectiveFormat === "carousel"
                          ? "Plans W10 with 6 tested agents (visual concept, copy deck, design and asset specs, accessibility QA, ready package, rights review) from approved brand knowledge only. Images are specified and image prompts prepared, nothing is rendered or generated; stops at human approval."
                          : platform === "youtube" && effectiveFormat === "long_video"
                          ? "Plans W08 long-form video with 7 tested agents (chaptered script, 16:9 storyboard, versioned cut manifest, captions, thumbnail, metadata with a chapter list, creative QA) from approved brand knowledge only. Holds when the knowledge is too thin for chapters; nothing is invented, rendered or uploaded; stops at human approval."
                          : platform === "youtube"
                          ? "Plans W09 Shorts with 7 tested agents (script, storyboard, cut manifest, captions, cover, metadata, creative QA) from approved brand knowledge only. Media is specified, not rendered; stops at human approval."
                          : "Plans with the pinned agent registry (workflow W12, 4 tested agents), drafts from approved brand knowledge only, and stops at human approval. Educational content only; other requests are refused or held."
                        : "Runs ContentTaskWorkflow: spend reservation, mock draft, approval request."}
                    </span>
                  </div>
                  <div className="field span-2">
                    <label htmlFor={ids.topic}>Content topic</label>
                    <input id={ids.topic} className="input" type="text" maxLength={200} placeholder="e.g. Five habits for consistent saving" value={topic} onChange={(e) => setTopic(e.target.value)} disabled={busy} required />
                  </div>
                  <div className="field span-2">
                    <label htmlFor={ids.brief}>Content brief</label>
                    <textarea id={ids.brief} className="textarea" maxLength={3700} placeholder="Audience, key points, tone, call to action…" value={brief} onChange={(e) => setBrief(e.target.value)} disabled={busy} />
                    <span className="field-hint">{composedBrief.length} / 4000 characters sent as the brief. Use synthetic content only: no client data.</span>
                  </div>
                  <div className="span-2 row">
                    <button type="submit" className="btn btn-primary" disabled={!canSubmit} data-testid="generate-button">
                      {busy ? <span className="spinner" aria-hidden="true" /> : <Icon name="studio" size={15} />}
                      {busy ? "Running workflow…" : "Generate sample content"}
                    </button>
                    <span className="small muted">Runs {engine === "central_brain" ? "CentralBrainWorkflow" : "ContentTaskWorkflow"} on local Temporal · zero spend · no delivery</span>
                  </div>
                </div>
              )}
            </form>
          </section>

          {busy && (
            <div role="status" data-testid="studio-running">
              <Notice tone="info" icon="workflows">
                Workflow running: reserving mock spend, generating the draft with the mock provider, then requesting approval…
              </Notice>
            </div>
          )}
          {error && (
            <div role="alert" data-testid="studio-error">
              <Notice tone="bad">{error}</Notice>
            </div>
          )}
          {result ? (
            <ResultPanel req={result} />
          ) : (
            !busy && (
              <section className="card">
                <EmptyState icon="file" title="No draft yet" testId="studio-empty">
                  Fill in the brief and choose Generate sample content. The result, workflow steps and approval status will
                  appear here.
                </EmptyState>
              </section>
            )
          )}
        </div>

        <div className="stack">
          <section className="card">
            <div className="card-head">
              <div>
                <h2>Recent requests</h2>
                <p>{past.length} in this scope</p>
              </div>
            </div>
            {past.length === 0 ? (
              <EmptyState icon="inbox" title="No content requests yet" testId="history-empty" />
            ) : (
              <ul className="list">
                {past.slice(0, 10).map((r) => (
                  <li key={r.request_id}>
                    <button
                      type="button"
                      className="list-row btn-ghost"
                      style={{ width: "100%", border: 0, background: result?.request_id === r.request_id ? "var(--surface-2)" : "transparent", textAlign: "left", cursor: "pointer" }}
                      onClick={() => setViewing(r.request_id)}
                    >
                      <span className={`platform-logo ${r.platform}`} style={{ width: 30, height: 30, borderRadius: 8 }}>
                        <Icon name={r.platform === "youtube" ? "youtube" : "whatsapp"} size={15} />
                      </span>
                      <span className="grow">
                        <span className="list-title" style={{ display: "block" }}>{r.brief.split("\n")[0].replace(/^Topic:\s*/, "")}</span>
                        <span className="list-sub">
                          {platformLabel(r.platform)} · {humanize(r.format)} · {formatUtc(r.created_at)}
                        </span>
                      </span>
                      <StatusBadge value={r.status} />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
          {effectiveBrand && <PresenterVideoPanel brandId={effectiveBrand} />}
          <Notice tone="warn" icon="lock">
            Generated drafts are synthetic and stop at the approval stage. Live publishing is OFF and paid providers are blocked
            by the ₹0 spend cap.
          </Notice>
        </div>
      </div>
    </>
  );
}

function OfflineStudio() {
  return (
    <>
      <Header />
      <section className="card">
        <EmptyState icon="plug" title="Content Studio needs Connected Sandbox Mode" testId="studio-offline">
          Drafts are generated by the backend workflow with the mock AI provider. Offline Demo Mode has no backend, so no
          content is generated here and no results are simulated.
        </EmptyState>
      </section>
    </>
  );
}

export function StudioView({ mode }: { mode: ApiMode }) {
  return mode === "offline-demo" ? <OfflineStudio /> : <ConnectedStudio />;
}
