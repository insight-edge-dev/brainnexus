"use client";

/**
 * /media Render panel (Batch 7 lane G over lane C): static creative, thumbnail and video rendered LOCALLY by the
 * sandbox renderer (Pillow images, FFmpeg video) from the caller's text or a Central Brain storyboard. This is not a
 * provider generation: no image, video or voice model is called. Every output is publish BLOCKED and shown with the
 * provenance the backend recorded. One Idempotency-Key per click. Disabled in Offline Demo Mode.
 */
import { useCallback, useId, useState } from "react";
import type { BrainExecutionList, RenderBundle, RenderedAsset, RendererStatusResponse } from "../../contracts/generated";
import { assetDownloadUrl, assetPreviewUrl, creativeApi, findStepOutput, previewKind, scriptSegments } from "../../lib/creative-client";
import type { ApiMode } from "../../lib/mode";
import type { Optional } from "../../lib/optional";
import { runsApi } from "../../lib/runs-client";
import { formatInt, humanize, shortId } from "../../lib/format";
import { NOT_REPORTED } from "../../lib/reported";
import { downloadName } from "../../lib/media-status";
import { useSandbox } from "../../lib/use-sandbox";
import { errText, newKey } from "../forms/shared";
import { MediaBadge } from "../m44/MediaBadge";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { Notice } from "../ui/primitives";

type Action = "static" | "thumbnail" | "video" | "carousel" | "voiceover";
type Workflow = "W06" | "W08" | "W09" | "W10" | "W12";
/** What the narration is made for, in the words of a person who makes content. */
const NEEDS: Record<Workflow, string> = { W06: "A planned piece of the calendar", W08: "A long video", W09: "A short video", W10: "A carousel", W12: "A WhatsApp message" };

export function RenderedItem({ a, brand }: { a: RenderedAsset; brand: string }) {
  const url = assetDownloadUrl(brand, a.asset_sha256);
  const preview = assetPreviewUrl(brand, a.asset_sha256);
  const kind = previewKind(a.mime_type, a.mime_type);
  const source = typeof a.provenance.source === "string" ? a.provenance.source : "not recorded";
  return (
    <li className="card card-pad stack" style={{ boxShadow: "none" }} data-testid="render-asset" data-mime={a.mime_type} data-publish={a.publish_status} data-sha={a.asset_sha256}>
      <div className="row">
        <strong className="grow">
          {humanize(a.role)} · {a.mime_type}
        </strong>
        <span className="badge badge-bad" data-testid="render-asset-publish">
          publish: {a.publish_status}
        </span>
        <MediaBadge of={a} />
      </div>
      {preview && kind === "image" && (
        // eslint-disable-next-line @next/next/no-img-element -- same-origin BFF bytes of the locally rendered artifact
        <img src={preview} alt={a.label || `Rendered ${a.role}`} style={{ maxWidth: "100%", maxHeight: 320, objectFit: "contain" }} data-testid="render-preview-image" />
      )}
      {preview && kind === "video" && <video src={preview} controls preload="metadata" style={{ maxWidth: "100%", maxHeight: 320 }} data-testid="render-preview-video" />}
      {preview && kind === "audio" && <audio src={preview} controls preload="metadata" data-testid="render-preview-audio" />}
      <p className="small muted" style={{ margin: 0 }}>
        {a.width && a.height ? `${a.width}×${a.height} · ` : ""}
        {a.duration_ms ? `${formatInt(a.duration_ms)} ms · ` : ""}
        {a.video_codec ? `${a.video_codec}${a.audio_codec ? `/${a.audio_codec}` : ""} · ` : ""}
        {formatInt(a.byte_size)} bytes · sha <code title={a.asset_sha256}>{shortId(a.asset_sha256, 12)}</code> · {source === "sandbox_rendered" ? "made on this server, not by an AI service" : `source ${humanize(source)}`}
      </p>
      {url && (
        <p className="small" style={{ margin: 0 }}>
          <a href={url} download={downloadName(a.asset_sha256.slice(0, 12), a)} data-testid="render-download">
            Download {a.role}
          </a>
        </p>
      )}
    </li>
  );
}

export function RenderResult({ r, brand }: { r: RenderBundle; brand: string }) {
  const ok = r.status === "RENDERED" || r.status === "RENDERED_WITH_ISSUES";
  const assets = r.assets ?? [];
  return (
    <div className="stack" role="status" data-testid="render-result" data-status={r.status}>
      <Notice tone={ok ? (r.status === "RENDERED" ? "ok" : "warn") : "bad"}>
        <strong>{humanize(r.status)}</strong> ({humanize(r.kind)}): {r.reason}. Bundle publish: <strong data-testid="render-publish">{r.publish ?? NOT_REPORTED}</strong>; approval effect{" "}
        {r.approval_effect ?? "NONE"}. Drawn by this system; no AI service made any image, video or voice.
      </Notice>
      {(r.provider_tasks ?? []).length > 0 && (
        <p className="small muted" data-testid="render-provider-tasks">
          {(r.provider_tasks ?? []).length} provider task(s) prepared as data only; none was executed (real generation disabled).
        </p>
      )}
      {assets.length > 0 && (
        <ul style={{ listStyle: "none", margin: 0, padding: 0 }} className="stack">
          {assets.map((a) => (
            <RenderedItem key={`${a.asset_sha256}-${a.role}`} a={a} brand={brand} />
          ))}
        </ul>
      )}
    </div>
  );
}

const loadExecutions = () => runsApi.brainExecutions();

function VideoSource({ disabled, onPick, design = false }: { disabled: boolean; design?: boolean; onPick: (storyboard: Record<string, unknown> | null, captions: Record<string, unknown> | null, note: string) => void }) {
  const id = useId();
  const ex = useSandbox<BrainExecutionList>(disabled ? "offline-demo" : "connected-sandbox", loadExecutions);
  const [chosen, setChosen] = useState("");
  const [busy, setBusy] = useState(false);
  const wanted = design ? ["W10"] : ["W09", "W08"];
  const items = (ex.state.data?.items ?? []).filter((e) => wanted.includes(e.spec_workflow_id ?? ""));
  async function load(execId: string) {
    setChosen(execId);
    if (!execId) return onPick(null, null, "");
    setBusy(true);
    try {
      const e = await runsApi.brainExecution(execId);
      if (design) {
        const d = findStepOutput(e.steps, "design");
        onPick(d, null, d ? `Carousel design from execution ${shortId(execId)}` : "That execution recorded no carousel design output.");
        return;
      }
      const sb = findStepOutput(e.steps, "storyboard");
      const cap = findStepOutput(e.steps, "captions");
      onPick(sb, cap, sb ? `Storyboard from execution ${shortId(execId)}${cap ? " with captions" : ""}` : "That execution recorded no storyboard output.");
    } catch (err) {
      onPick(null, null, errText(err));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="field span-2">
      <label htmlFor={`${id}-ex`}>{design ? "Design (from a planned carousel)" : "Storyboard (from a planned video)"}</label>
      <select id={`${id}-ex`} className="select" value={chosen} disabled={disabled || busy} onChange={(e) => load(e.target.value)} data-testid={design ? "render-design-source" : "render-video-source"}>
        <option value="">{items.length ? "Choose an execution…" : design ? "None yet: plan a carousel in Content Studio" : "None yet: plan a video in Content Studio"}</option>
        {items.map((e) => (
          <option key={e.execution_id} value={e.execution_id}>
            {e.spec_workflow_id} · {shortId(e.execution_id, 12)} · {humanize(e.status)}
          </option>
        ))}
      </select>
    </div>
  );
}

const SUBMIT_LABEL: Record<Action, string> = {
  static: "Render static creative",
  thumbnail: "Render thumbnail",
  video: "Render video",
  carousel: "Render carousel",
  voiceover: "Prepare voiceover",
};

/** ``storeNotConfigured``: the library reported MEDIA_STORE_NOT_CONFIGURED; rendering would be refused (503), so the
 * action is disabled with that reason instead of failing after the click. */
export function RenderPanel({ mode, brand, onRendered, storeNotConfigured = null }: { mode: ApiMode; brand: string; onRendered: () => void; storeNotConfigured?: string | null }) {
  const offline = mode === "offline-demo";
  const id = useId();
  const loadRenderer = useCallback(() => creativeApi.renderer(), []);
  const renderer = useSandbox<Optional<RendererStatusResponse>>(offline ? "offline-demo" : "connected-sandbox", loadRenderer);
  const [action, setAction] = useState<Action>("static");
  const [headline, setHeadline] = useState("");
  const [body, setBody] = useState("");
  const [variant, setVariant] = useState<"16:9" | "9:16">("16:9");
  const [format, setFormat] = useState<"short_video" | "long_video">("short_video");
  const [storyboard, setStoryboard] = useState<Record<string, unknown> | null>(null);
  const [captions, setCaptions] = useState<Record<string, unknown> | null>(null);
  const [sourceNote, setSourceNote] = useState("");
  const [design, setDesign] = useState<Record<string, unknown> | null>(null);
  const [carouselProfile, setCarouselProfile] = useState<"whatsapp:carousel" | "youtube:carousel">("whatsapp:carousel");
  const [slideshow, setSlideshow] = useState(false);
  const [script, setScript] = useState("");
  const [voWorkflow, setVoWorkflow] = useState<Workflow>("W09");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<RenderBundle | null>(null);
  const rs = renderer.state.data;
  const status = rs?.available ? rs.data : null;
  const videoUnavailable = status ? status.video_renderer !== "ffmpeg" : false;

  let reason: string | null = null;
  if (offline) reason = "Offline Demo Mode: rendering needs the system";
  else if (rs && !rs.available) reason = `Rendering not available: ${rs.reason}`;
  else if (storeNotConfigured) reason = `Rendering not available: the media store is not configured (${storeNotConfigured})`;
  else if (!brand) reason = "Choose a brand first";
  else if (action === "static" && !headline.trim()) reason = "A headline is required";
  else if (action === "video" && videoUnavailable) reason = "Videos cannot be made on this installation";
  else if (action === "video" && !storyboard) reason = "Choose a planned video with a storyboard";
  else if (action === "carousel" && !design) reason = "Choose a planned carousel with a design";
  else if (action === "voiceover" && scriptSegments(script).length === 0) reason = "Write at least one script line";

  async function run() {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const key = newKey();
      let r: RenderBundle;
      if (action === "static") r = await creativeApi.renderStatic({ brand_id: brand, headline: headline.trim(), body: body.trim() || undefined }, key);
      else if (action === "thumbnail") r = await creativeApi.renderThumbnail({ brand_id: brand, variant, headline: headline.trim() || null }, key);
      else if (action === "carousel") r = await creativeApi.renderCarousel({ brand_id: brand, design: design as never, profile_key: carouselProfile, slideshow }, key);
      else if (action === "voiceover")
        r = await creativeApi.prepareVoiceover({ brand_id: brand, task_id: `vo-${crypto.randomUUID()}`, workflow_id: voWorkflow, segments: scriptSegments(script) }, key);
      else r = await creativeApi.renderVideo({ brand_id: brand, format, storyboard: storyboard as never, captions: (captions as never) ?? null }, key);
      setResult(r);
      onRendered();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  const dis = offline || busy;
  return (
    <section className="card" data-testid="media-render">
      <div className="card-head">
        <div>
          <h2>
            Render <SyntheticLabel />
          </h2>
          <p>
            Pictures and videos drawn by this system from text layouts, without an AI service. They cannot be published.
          </p>
        </div>
      </div>
      <div className="card-body stack">
        {status && (
          <p className="small muted" data-testid="render-renderer" data-video={status.video_renderer}>
            Image renderer {status.image_renderer} · video renderer {status.video_renderer === "ffmpeg" ? "FFmpeg" : "unavailable"} · real generation {humanize(status.real_generation)} · layout {status.layout_id} (not brand-approved)
          </p>
        )}
        <div className="form-grid">
          <div className="field">
            <label htmlFor={`${id}-a`}>Render</label>
            <select id={`${id}-a`} className="select" value={action} disabled={dis} onChange={(e) => setAction(e.target.value as Action)} data-testid="render-action">
              <option value="static">Static creative (image)</option>
              <option value="thumbnail">Thumbnail (image)</option>
              <option value="video">Video from a storyboard</option>
              <option value="carousel">Carousel slides from a design</option>
              <option value="voiceover">Voiceover from a script (speech task prepared, not sent)</option>
            </select>
          </div>
          {action === "carousel" && (
            <div className="field">
              <label htmlFor={`${id}-cp`}>Carousel profile</label>
              <select id={`${id}-cp`} className="select" value={carouselProfile} disabled={dis} onChange={(e) => setCarouselProfile(e.target.value as "whatsapp:carousel" | "youtube:carousel")} data-testid="render-carousel-profile">
                <option value="whatsapp:carousel">WhatsApp carousel</option>
                <option value="youtube:carousel">YouTube carousel</option>
              </select>
              <label className="small">
                <input type="checkbox" checked={slideshow} disabled={dis} onChange={(e) => setSlideshow(e.target.checked)} data-testid="render-carousel-slideshow" /> Also encode an MP4 slideshow
              </label>
            </div>
          )}
          {action === "voiceover" && (
            <div className="field">
              <label htmlFor={`${id}-vw`}>For which piece</label>
              <select id={`${id}-vw`} className="select" value={voWorkflow} disabled={dis} onChange={(e) => setVoWorkflow(e.target.value as Workflow)} data-testid="render-voiceover-workflow">
                {(["W06", "W08", "W09", "W10", "W12"] as const).map((w) => (
                  <option key={w} value={w}>
                    {NEEDS[w]}
                  </option>
                ))}
              </select>
            </div>
          )}
          {action === "voiceover" && (
            <div className="field span-2">
              <label htmlFor={`${id}-vs`}>Script (one line per segment)</label>
              <textarea id={`${id}-vs`} className="textarea" maxLength={8000} value={script} disabled={dis} onChange={(e) => setScript(e.target.value)} data-testid="render-voiceover-script" />
            </div>
          )}
          {action === "thumbnail" && (
            <div className="field">
              <label htmlFor={`${id}-v`}>Aspect</label>
              <select id={`${id}-v`} className="select" value={variant} disabled={dis} onChange={(e) => setVariant(e.target.value as "16:9" | "9:16")}>
                <option value="16:9">16:9</option>
                <option value="9:16">9:16</option>
              </select>
            </div>
          )}
          {action === "video" && (
            <div className="field">
              <label htmlFor={`${id}-f`}>Format</label>
              <select id={`${id}-f`} className="select" value={format} disabled={dis} onChange={(e) => setFormat(e.target.value as "short_video" | "long_video")}>
                <option value="short_video">Short video</option>
                <option value="long_video">Long video</option>
              </select>
            </div>
          )}
          {(action === "static" || action === "thumbnail") && (
            <div className="field span-2">
              <label htmlFor={`${id}-h`}>Headline{action === "thumbnail" ? " (optional)" : ""}</label>
              <input id={`${id}-h`} className="input" maxLength={120} value={headline} disabled={dis} onChange={(e) => setHeadline(e.target.value)} data-testid="render-headline" />
            </div>
          )}
          {action === "static" && (
            <div className="field span-2">
              <label htmlFor={`${id}-b`}>Body (optional)</label>
              <textarea id={`${id}-b`} className="textarea" maxLength={600} value={body} disabled={dis} onChange={(e) => setBody(e.target.value)} />
            </div>
          )}
          {action === "video" && (
            <VideoSource
              disabled={dis}
              onPick={(sb, cap, note) => {
                setStoryboard(sb);
                setCaptions(cap);
                setSourceNote(note);
              }}
            />
          )}
          {action === "carousel" && (
            <VideoSource
              design
              disabled={dis}
              onPick={(d, _c, note) => {
                setDesign(d);
                setSourceNote(note);
              }}
            />
          )}
        </div>
        {action === "voiceover" && (
          <p className="small muted" data-testid="render-voiceover-note">
            The order for a voice is only prepared: no voice is made and nothing is spent. A sound file made here is a test placeholder.
          </p>
        )}
        {(action === "video" || action === "carousel") && sourceNote && <p className="small muted" data-testid="render-video-note">{sourceNote}</p>}
        <div className="btn-row">
          <button type="button" className="btn btn-primary" onClick={run} disabled={busy || !!reason} title={reason ?? ""} data-testid="render-submit">
            <Icon name="box" size={14} /> {busy ? "Working…" : SUBMIT_LABEL[action]}
          </button>
        </div>
        {reason && (
          <p className="muted small" data-testid="render-disabled-reason">
            {reason}.
          </p>
        )}
        {error && <Notice tone="bad">{error}</Notice>}
        {result && <RenderResult r={result} brand={brand} />}
      </div>
    </section>
  );
}
