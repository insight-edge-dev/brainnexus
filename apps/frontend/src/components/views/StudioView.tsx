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
import { OwnRecordsOnly, useClientRead } from "../ClientReadGate";
import { SyntheticLabel } from "../SyntheticLabel";
import { ConnectionError } from "../ConnectionError";
import { SandboxApiError, sandboxApi } from "../../lib/sandbox-client";
import { useRetryAll, useSandbox } from "../../lib/use-sandbox";
import { formatTimeUtc, formatUtc, humanize, platformLabel, shortId } from "../../lib/format";
import { countText } from "../../lib/reported";
import { adaptText, claimText, STAND_IN, stateText, stepText, stoppedText, whoText } from "../../lib/studio-words";
import { SectionGate } from "../m41/common";
import { Icon } from "../ui/Icon";
import { EmptyState, LoadingState, Notice, PageHeader, StatusBadge } from "../ui/primitives";
import { CreativePackage, isCreativeMedia } from "./CreativePackage";
import { BrainExecutionLoader } from "./BrainExecutionDetail";
import { useClientAudience } from "../../lib/use-audience";
import { PresenterVideoPanel } from "./PresenterVideoPanel"; // home lane B: W08 presenter segment (HeyGen pilot)

/** Format options offered per planning-scope platform. The backend records the value with the request. */
const FORMATS: Record<string, { value: string; label: string }[]> = {
  whatsapp: [
    { value: "text_post", label: "Text post" },
    { value: "broadcast_message", label: "Broadcast message" },
    { value: "status_update", label: "Status update" },
    { value: "static_post", label: "Picture post (plan)" },
    { value: "carousel", label: "Carousel (plan)" },
  ],
  youtube: [
    { value: "short_script", label: "Short video script" },
    { value: "video_description", label: "Video description" },
    { value: "community_post", label: "Community post" },
    { value: "long_video", label: "Long video (plan)" },
    { value: "static_post", label: "Picture post (plan)" },
    { value: "carousel", label: "Post with several pictures (plan)" },
  ],
};

/** The two ways to a stand-in draft. The short one stays the default. */
const ENGINES = [
  { value: "sandbox_workflow", label: "Short: only the brief" },
  { value: "central_brain", label: "Complete: with the knowledge of the brand" },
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
          Order a stand-in draft and follow it to the approval. No AI service writes here: the texts only show how the work runs. <SyntheticLabel />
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
  const client = useClientAudience();
  const long = (media.format ?? "").startsWith("long-form");
  return (
    <div data-testid={long ? "studio-long-package" : "studio-short-package"}>
      <div className="row" style={{ marginBottom: "0.4rem" }}>
        <span className="field-label">
          {long ? `Long-form video package · version ${media.version ?? 1}` : "Short-video package"} · a plan, no video was made
        </span>
        <SyntheticLabel />
      </div>
      <div className="grid grid-2">
        <ul className="small stack" style={{ gap: "0.25rem", listStyle: "none", padding: 0, margin: 0 }}>
          {client ? null : <li>Profile <span className="mono">{media.profile ?? "—"}</span></li>}
          <li>Planned duration {media.duration_s ?? "—"} s · {countText(media.shots)} shots · {countText(media.caption_cues)} caption cues</li>
          <li>Cover headline “{media.cover_headline ?? "—"}”</li>
          <li>Hashtags {(media.hashtags ?? []).join(" ") || "—"}</li>
        </ul>
        <ul className="small stack" style={{ gap: "0.25rem", listStyle: "none", padding: 0, margin: 0 }}>
          {Object.entries(media.assets ?? {}).map(([k, h]) => (
            <li key={k}>
              {humanize(k)} {client ? "planned" : <span className="mono">{shortId(h, 16)}</span>}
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
        <span className="field-label grow">The plan and what each step did</span>
        <button type="button" className="btn btn-sm" aria-expanded={open} onClick={() => setOpen((o) => !o)} data-testid="studio-brain-plan-toggle">
          {open ? "Hide plan" : "Show plan"}
        </button>
        <Link className="btn btn-sm" href="/runs">
          See all runs
        </Link>
      </div>
      {open && <BrainExecutionLoader executionId={executionId} />}
    </div>
  );
}

function ResultPanel({ req }: { req: ContentRequestOut }) {
  const client = useClientAudience();
  const fitted = adaptText(req.optimization_proposal?.rounds, req.platform);
  const claim = req.claim_check as { status?: string; claims?: unknown; regulated_property?: boolean } | null;
  const brain = req.engine === "central_brain";
  const creative = isCreativeMedia(req.media) ? req.media : null;
  const media = creative ? null : ((req.media ?? null) as ShortMedia | null);
  const planned = req.spec_workflow_id === "W08" || req.spec_workflow_id === "W09" ? "The video is planned, not made." : req.spec_workflow_id === "W10" ? "The pictures are planned, not made." : "";
  return (
    <section className="card" data-testid="studio-result">
      <div className="card-head">
        <div>
          <h2>Stand-in draft</h2>
          <p>
            {platformLabel(req.platform)} · {humanize(req.format)} · {formatUtc(req.created_at)}
          </p>
        </div>
        <StatusBadge value={req.status} label={stateText(req.status)} />
      </div>
      <div className="card-body stack">
        <div className="grid grid-2">
          <div>
            <div className="field-label" style={{ marginBottom: "0.5rem" }}>What was done</div>
            {req.steps.length === 0 && (
              <p className="small muted" data-testid="studio-steps-empty">
                No steps were recorded for this order.
              </p>
            )}
            <ol className="steps" data-testid="studio-steps">
              {req.steps.map((s) => (
                <li key={s.step} className="step">
                  <StepIcon status={s.status} />
                  <div>
                    <div className="step-name">{stepText(s.step)}</div>
                    <div className="step-meta">
                      {[whoText(s.agent_role), s.finished_at ? formatTimeUtc(s.finished_at) : s.started_at ? `started ${formatTimeUtc(s.started_at)}` : null, s.error_code ? stoppedText(s.error_code) : null].filter(Boolean).join(" · ")}
                    </div>
                  </div>
                  <StatusBadge value={s.status} label={stateText(s.status)} />
                </li>
              ))}
            </ol>
            <p className="small muted mt-1" data-testid="studio-cost">
              {/* as reported in the request's metrics; synthetic mock units, never money */}
              Cost: {(() => {
                const u = req.metrics?.units_reserved;
                return typeof u === "number" ? `${u} test units set aside; nothing is billed` : `test units ${countText(null)}`;
              })()}
            </p>
            <p className="small muted mt-1">{planned} Nothing is published.</p>
          </div>
          <div className="stack">
            <div>
              <div className="field-label" style={{ marginBottom: "0.4rem" }}>Approval</div>
              {req.approval ? (
                <Notice tone="warn" icon="approvals">
                  Sent to the approvals by itself · <StatusBadge value={req.approval.status} label={stateText(req.approval.status)} />{" "}
                  <Link href="/approvals">Open the approvals</Link>
                </Notice>
              ) : (
                <Notice tone="bad">No approval was asked for.</Notice>
              )}
            </div>
            {claim && (
              <div>
                <div className="field-label" style={{ marginBottom: "0.4rem" }}>Statements in the draft</div>
                <p className="small">
                  <StatusBadge value={claim.status ?? "unknown"} label={claim.status ? stateText(claim.status) : "Not reported"} /> {claim.regulated_property ? "· special rules apply to this subject" : ""}
                </p>
                <p className="small muted mt-1" data-testid="studio-claims">{claimText(claim)}</p>
              </div>
            )}
            {fitted && (
              <div>
                <div className="field-label" style={{ marginBottom: "0.4rem" }}>Channel</div>
                <p className="small">{fitted}</p>
              </div>
            )}
          </div>
        </div>
        {brain && req.brain_execution_id && <BrainPlanSection executionId={req.brain_execution_id} />}
        {media && <ShortPackage media={media} />}
        {creative && <CreativePackage media={creative} />}
        <div>
          <div className="row" style={{ marginBottom: "0.4rem" }}>
            <span className="field-label">The stand-in text</span>
            <SyntheticLabel />
          </div>
          <p className="small" data-testid="studio-stand-in" style={{ margin: "0 0 0.4rem" }}>{STAND_IN}</p>
          <div className="draft" data-testid="studio-draft">{req.draft ?? "No text was made."}</div>
        </div>
        <details>
          <summary className="small muted" style={{ cursor: "pointer" }}>Brief sent</summary>
          <div className="draft mt-1" style={{ maxHeight: 180 }}>{req.brief}</div>
        </details>
        {client ? null : (
          <details className="support small" data-testid="studio-support">
            <summary>Details for support</summary>
            <p style={{ overflowWrap: "anywhere" }}>
              Order: <code>{req.request_id}</code> · Queue: <code>{req.workflow_id}</code>
              {req.brain_execution_id ? <> · Run: <code>{req.brain_execution_id}</code> ({req.spec_workflow_id})</> : null}
            </p>
          </details>
        )}
      </div>
    </section>
  );
}

function ConnectedStudio() {
  const client = useClientAudience();
  const brands = useSandbox<BrandList>("connected-sandbox", sandboxApi.brands);
  const channels = useSandbox<ChannelList>("connected-sandbox", sandboxApi.channels);
  const ctx = useSandbox<ContextResponse>("connected-sandbox", sandboxApi.context);
  const reading = !!useClientRead();
  const history = useSandbox<ContentRequestList>("connected-sandbox", sandboxApi.newestContentRequests);
  const retryAll = useRetryAll(brands.retry, channels.retry, ctx.retry);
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
        if (!cancelled) setError(e instanceof SandboxApiError ? e.message : "This order could not be opened.");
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
      setError(e instanceof SandboxApiError ? e.message : "The stand-in draft could not be made.");
    } finally {
      setBusy(false);
    }
  }

  // the list of orders has its own place to load and to fail: the form does not wait for it
  const failed = [brands, channels, ctx].find((s) => s.state.status === "error");
  if (failed?.state.error) {
    return (
      <>
        <Header />
        <ConnectionError error={failed.state.error} onRetry={retryAll} />
      </>
    );
  }
  if (!brands.state.data || !channels.state.data || !ctx.state.data) {
    return (
      <>
        <Header />
        <LoadingState label="Loading brands and channels…" rows={2} />
      </>
    );
  }

  const canSubmit = !busy && !!effectiveChannel && !!effectiveFormat && composedBrief.length > 0 && composedBrief.length <= 4000;

  return (
    <>
      <Header />
      <div className="grid grid-main">
        <div className="stack">
          <OwnRecordsOnly>
            <section className="card">
              <div className="card-head">
                <div>
                  <h2>Order a stand-in draft</h2>
                  <p>Only channels that are open for planning can be chosen.</p>
                </div>
                <span className="badge badge-info">No AI service</span>
              </div>
              <form
                className="card-body"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (canSubmit) void generate();
                }}
              >
                {brandList.length === 0 ? (
                  <EmptyState icon="users" title="No brand to make content for">Your account belongs to no brand yet. An administrator of the client adds it.</EmptyState>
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
                      <label htmlFor={ids.channel}>Channel</label>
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
                      <span className="field-hint">{scopeChannels.length} open for planning{disabledCount ? ` · ${disabledCount} more are switched off` : ""}</span>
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
                      <label htmlFor={ids.engine}>Kind of draft</label>
                      <select id={ids.engine} className="select" value={engine} onChange={(e) => setEngine(e.target.value as Engine)} disabled={busy} data-testid="engine-select">
                        {ENGINES.map((en) => (
                          <option key={en.value} value={en.value}>{en.label}</option>
                        ))}
                      </select>
                      <span className="field-hint">
                        {engine === "central_brain"
                          ? effectiveFormat === "static_post" || effectiveFormat === "carousel"
                            ? "Plans pictures and their texts from the approved knowledge of the brand. Nothing is drawn yet; the plan waits for approval."
                            : platform === "youtube" && effectiveFormat === "long_video"
                            ? "Plans a long video with script, storyboard, subtitles and chapters from the approved knowledge of the brand. It stops when there is too little knowledge; the plan waits for approval."
                            : platform === "youtube"
                            ? "Plans a Short with script, storyboard, subtitles and cover from the approved knowledge of the brand. No video is made yet; the plan waits for approval."
                            : "Puts a stand-in text together from the approved knowledge of the brand; it waits for approval. Educational subjects only: other wishes are refused."
                          : "Puts a short stand-in text together from the brief and asks for approval."}
                      </span>
                    </div>
                    <div className="field span-2">
                      <label htmlFor={ids.topic}>Content topic</label>
                      <input id={ids.topic} className="input" type="text" maxLength={200} placeholder="e.g. Five habits for consistent saving" value={topic} onChange={(e) => setTopic(e.target.value)} disabled={busy} required />
                    </div>
                    <div className="field span-2">
                      <label htmlFor={ids.brief}>Content brief</label>
                      <textarea id={ids.brief} className="textarea" maxLength={3700} placeholder="Audience, key points, tone, call to action…" value={brief} onChange={(e) => setBrief(e.target.value)} disabled={busy} />
                      <span className="field-hint">{composedBrief.length} / 4000 characters</span>
                    </div>
                    <div className="span-2 row">
                      <button type="submit" className="btn btn-primary" disabled={!canSubmit} data-testid="generate-button">
                        {busy ? <span className="spinner" aria-hidden="true" /> : <Icon name="studio" size={15} />}
                        {busy ? "Working…" : "Make a stand-in draft"}
                      </button>
                      <span className="small muted">{engine === "central_brain" ? "All steps, up to a minute" : "One short step"} · costs nothing · nothing is delivered</span>
                    </div>
                  </div>
                )}
              </form>
            </section>
          </OwnRecordsOnly>

          {busy && (
            <div role="status" data-testid="studio-running">
              <Notice tone="info" icon="workflows">
                Putting the stand-in text together and asking for approval…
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
                <EmptyState icon="file" title={reading ? "No order opened" : "No draft yet"} testId="studio-empty">
                  {reading ? "Open an order from the list to see its result." : "Fill in the brief and choose Make a stand-in draft. The text, the steps and the approval appear here."}
                </EmptyState>
              </section>
            )
          )}
        </div>

        <div className="stack">
          <section className="card">
            <div className="card-head">
              <div>
                <h2>Recent orders</h2>
                <p data-testid="studio-orders-count">{history.state.data ? (history.state.data.total > history.state.data.items.length ? `The newest ${history.state.data.items.length} of ${history.state.data.total}` : `${history.state.data.total} in all`) : ""}</p>
              </div>
            </div>
            <SectionGate state={history.state} retry={history.retry} what="the orders" testId="studio-orders">
            {(list) => list.items.length === 0 ? (
              <EmptyState icon="inbox" title="No order yet" testId="history-empty" />
            ) : (
              <ul className="list">
                {list.items.map((r) => (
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
                        <span className="list-title" style={{ display: "block" }}>{r.subject || "Without a subject"}</span>
                        <span className="list-sub">
                          {platformLabel(r.platform)} · {humanize(r.format)} · {formatUtc(r.created_at)}
                        </span>
                      </span>
                      <StatusBadge value={r.status} label={stateText(r.status)} />
                    </button>
                  </li>
                ))}
              </ul>
            )}
            </SectionGate>
          </section>
          {effectiveBrand && !client && <OwnRecordsOnly><PresenterVideoPanel brandId={effectiveBrand} /></OwnRecordsOnly>}
          <Notice tone="warn" icon="lock">
            Every text here is a stand-in. Nothing is published.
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
        <EmptyState icon="plug" title="Content Studio is not part of the offline demonstration" testId="studio-offline">
          Nothing is written here and no result is pretended.
        </EmptyState>
      </section>
    </>
  );
}

export function StudioView({ mode }: { mode: ApiMode }) {
  return mode === "offline-demo" ? <OfflineStudio /> : <ConnectedStudio />;
}
