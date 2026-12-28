"use client";

/**
 * /media: media library, asset detail/validation, PROPOSED creative profiles and two check tools (lane D,
 * /sandbox/v1/creative/*).
 *
 * - Library (GET /creative/assets) and detail (GET /creative/assets/{sha}): metadata read from file headers only.
 *   Nothing is decoded or played (playback_tested is false); this page renders no asset bytes. 503
 *   MEDIA_STORE_NOT_CONFIGURED shows "media store not configured"; a plain 404/405 shows "not available in this build".
 * - Validate (GET /creative/assets/{sha}/validate): verdict against a PROPOSED profile; a PASS approves nothing.
 * - Profiles (GET /creative/profiles): YouTube Shorts / long-form profiles are PROPOSED, never approvals.
 * - Tools (POST /creative/subtitles/validate, /creative/rights/check): pure checks, disabled offline. Rights not
 *   provably cleared (UNKNOWN included) are BLOCKED for publish.
 * - Storage (GET /creative/lifecycle; Mission 41 lane B, operator OP-12, PROPOSED beyond RC4): the storage backend
 *   (local, S3 or Cloudinary), each registered asset's provider identity (public id + version, never a URL) with its
 *   SYNTHETIC/REAL label, and the brand's usage from the NON_BILLABLE ledger (prices PENDING_OWNER; "Not reported" is
 *   never shown as zero). 503 CLOUDINARY_NOT_AUTHORIZED reads as "media store not configured" with the backend's codes.
 * Rendered locally by the backend: an SVG storyboard contact sheet and a PNG layout wireframe only. Video, voice,
 * thumbnails, music and encoding are manifests. No upload, generation, render, publish or licence-grant control here.
 */
import { useCallback, useId, useState, type ReactNode } from "react";
import type { ApiMode } from "../../lib/mode";
import type { AssetLifecycleResponse, BrandList, LifecycleBody, LifecycleListResponse } from "../../contracts/generated";
import {
  MEDIA_LICENSE_STATUSES,
  MEDIA_SOURCE_KINDS,
  type AssetValidateResponse,
  type CreativeAssetList,
  type CreativeProfilesView,
  type MediaLicenseStatus,
  type MediaSourceKind,
  type RightsCheckResponse,
  type StoredAsset,
  type SubtitleCheckResponse,
} from "../../lib/creative-client";
import { assetPreviewUrl, creativeApi, isSha256, nowUtcMs, previewKind, probeDownload, publishLabel, type DownloadProbe, type StoreResult } from "../../lib/creative-client";
import type { Optional } from "../../lib/optional";
import { sandboxApi } from "../../lib/sandbox-client";
import { pickBrand, useConsoleResource } from "../../lib/use-workflow";
import { formatInt, humanize, shortId } from "../../lib/format";
import { MOCK_CREATIVE_ASSETS, MOCK_CREATIVE_PROFILES, MOCK_CREATIVE_VALIDATE } from "../../mock/creative";
import { MOCK_WORKFLOW_BRANDS } from "../../mock/workflows";
import { RenderPanel } from "./MediaRender";
import { DevPrincipalSwitch } from "../DevPrincipalSwitch";
import { BrandSelect, errText, newKey } from "../forms/shared";
import { OwnRecordsOnly } from "../ClientReadGate";
import { ScopeRequired } from "../ScopeRequired";
import { bytesText, rightsWord, storedName } from "../../lib/media-library-client";
import { downloadName } from "../../lib/media-status";
import { MediaBadge } from "../m44/MediaBadge";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, Notice, PageHeader } from "../ui/primitives";
import { ApiUnavailable, ResourceGate, SectionState } from "../ui/resource";
import { OfflineSampleNotice } from "../ui/workflow";
import { MediaCatalog } from "./MediaCatalog";
import { MediaTools } from "./MediaTools";

const C = {
  assets: "GET /sandbox/v1/creative/assets",
  profiles: "GET /sandbox/v1/creative/profiles",
};
const ASSETS_SAMPLE: StoreResult<CreativeAssetList> = { state: "OK", data: MOCK_CREATIVE_ASSETS };
const PROFILES_SAMPLE: Optional<CreativeProfilesView> = { available: true, data: MOCK_CREATIVE_PROFILES };
const NO_BRAND: StoreResult<CreativeAssetList> = { state: "UNAVAILABLE", reason: "no brand in scope" };

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="Media"
      title="Media Tools"
      subtitle="Look at the stored files of a brand in detail: format, size, sound, subtitles, rights and whether they fit each platform. For browsing, use the Media Library."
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

function Card({ title, sub, children, testId, badge }: { title: ReactNode; sub: string; children: ReactNode; testId: string; badge?: ReactNode }) {
  return (
    <section className="card" data-testid={testId}>
      <div className="card-head">
        <div>
          <h2>
            {title} <SyntheticLabel />
          </h2>
          <p>{sub}</p>
        </div>
        {badge}
      </div>
      <div className="card-body stack">{children}</div>
    </section>
  );
}

function StoreState<T>({ r, what, contract, testId, children }: { r: StoreResult<T>; what: string; contract: string; testId: string; children: (d: T) => ReactNode }) {
  if (r.state === "STORE_NOT_CONFIGURED")
    return (
      <div className="notice warn" data-testid={testId} data-state="STORE_NOT_CONFIGURED">
        <Icon name="database" size={16} />
        <div>
          <strong>Media store not configured.</strong> The system&apos;s media store is not available ({r.message}). Nothing is assumed and no sample is shown.
        </div>
      </div>
    );
  if (r.state === "UNAVAILABLE") return <ApiUnavailable what={what} reason={r.reason} contract={contract} testId={testId} />;
  return <>{children(r.data)}</>;
}

const v = (x: number | string | null | undefined, unit = "") => (x === null || x === undefined ? "Not read" : `${typeof x === "number" ? formatInt(x) : x}${unit}`);

/**
 * Download + preview (Batch 7): probes GET /creative/assets/{sha}/download once. `<img>`/`<video>` only when the stored
 * record's MIME and the served content type agree and are raster image / MP4 / WebM; anything else is download-only.
 */
function MediaPreview({ a, brand, offline }: { a: StoredAsset; brand: string; offline: boolean }) {
  const [probe, setProbe] = useState<DownloadProbe | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function check() {
    setBusy(true);
    setError(null);
    try {
      setProbe(await probeDownload(brand, a.sha256));
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  if (offline) {
    return (
      <p className="muted" data-testid="asset-preview" data-state="OFFLINE">
        There is no preview or download in the offline demonstration.
      </p>
    );
  }
  const kind = probe?.state === "AVAILABLE" ? previewKind(a.info.mime_type, probe.contentType) : null;
  // Inline display uses the preview route (Content-Disposition inline, image/video/audio/captions only); the link
  // below keeps the download route.
  const inline = assetPreviewUrl(brand, a.sha256) ?? "";
  return (
    <div className="stack" data-testid="asset-preview" data-state={probe?.state ?? "NOT_CHECKED"} data-kind={kind ?? "none"}>
      {!probe && (
        <div className="btn-row">
          <button type="button" className="btn" onClick={check} disabled={busy} data-testid="asset-preview-load">
            <Icon name="box" size={14} /> {busy ? "Checking…" : "Load preview & download"}
          </button>
        </div>
      )}
      {error && <Notice tone="bad">{error}</Notice>}
      {probe?.state === "UNAVAILABLE" && <Notice tone="warn">Download not available: {probe.reason}.</Notice>}
      {probe?.state === "STORE_NOT_CONFIGURED" && <Notice tone="warn">Download not available: the media store is not configured ({probe.message}).</Notice>}
      {probe?.state === "AVAILABLE" && (
        <>
          {kind === "image" && (
            // eslint-disable-next-line @next/next/no-img-element -- same-origin BFF bytes; next/image would re-encode the stored artifact
            <img src={inline} alt={a.label || `Asset ${shortId(a.sha256)}`} style={{ maxWidth: "100%", maxHeight: 360, objectFit: "contain" }} data-testid="asset-preview-image" />
          )}
          {kind === "video" && (
            <video src={inline} controls preload="metadata" style={{ maxWidth: "100%", maxHeight: 360 }} data-testid="asset-preview-video" />
          )}
          {kind === "audio" && <audio src={inline} controls preload="metadata" data-testid="asset-preview-audio" />}
          {!kind && (
            <p className="muted small" data-testid="asset-preview-none">
              No inline preview: the content type ({probe.contentType ?? "not reported"}; record {a.info.mime_type ?? "not read"}) is not a raster image, MP4/WebM video or WAV audio, or the two disagree.
            </p>
          )}
          <p className="small">
            <a href={probe.url} download={downloadName(a.sha256.slice(0, 12), { synthetic: true })} data-testid="asset-download">
              Download file
            </a>{" "}
            <span className="muted">({formatInt(a.byte_size)} bytes, {probe.contentType ?? "type not reported"}) · <MediaBadge of={{ synthetic: true }} /></span>
          </p>
        </>
      )}
    </div>
  );
}

function AssetDetail({ a, brand, offline }: { a: StoredAsset; brand: string; offline: boolean }) {
  const id = useId();
  const [format, setFormat] = useState<"short_video" | "long_video">("short_video");
  const [role, setRole] = useState<"video" | "cover" | "voiceover">("cover");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [res, setRes] = useState<StoreResult<AssetValidateResponse> | null>(offline ? { state: "OK", data: MOCK_CREATIVE_VALIDATE } : null);
  const pub = publishLabel(a.provenance.license_status);
  const i = a.info;
  async function validate() {
    setBusy(true);
    setError(null);
    try {
      setRes(await creativeApi.validate(brand, a.sha256, format, role));
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="stack" data-testid="asset-detail" data-sha={a.sha256}>
      <MediaPreview a={a} brand={brand} offline={offline} />
      <AssetLifecycle sha={a.sha256} brand={brand} offline={offline} />
      <dl className="kv">
        <dt>Stored name</dt>
        <dd>{a.label || "None"} · <code title={a.sha256}>{shortId(a.sha256, 12)}</code></dd>
        <dt>Format / MIME</dt>
        <dd>
          {i.format} / {i.mime_type ?? "Not read"} ({i.kind})
        </dd>
        <dt>Size</dt>
        <dd>{formatInt(a.byte_size)} bytes</dd>
        <dt>Frame</dt>
        <dd>
          {v(i.width)} × {v(i.height)} · aspect {v(i.aspect)}
        </dd>
        <dt>Duration</dt>
        <dd>{v(i.duration_ms, " ms")}</dd>
        <dt>Codecs</dt>
        <dd>
          video {v(i.video_codec)} · audio {v(i.audio_codec)}
        </dd>
        <dt>Inspection</dt>
        <dd data-testid="asset-inspection">
          Headers only ({i.inspected_by}); not decoded or played (playback tested: false)
        </dd>
        <dt>Problems</dt>
        <dd>{(i.problems ?? []).length ? (i.problems ?? []).join("; ") : "None recorded"}</dd>
        <dt>Provenance</dt>
        <dd>
          {a.provenance.source === "sandbox_rendered" ? "Made on this server" : humanize(a.provenance.source)} · licence {a.provenance.license_status}
          {a.provenance.license_evidence_ref ? ` · evidence ${a.provenance.license_evidence_ref}` : ""} · recorded by {a.provenance.recorded_by ?? "unknown"}
        </dd>
        <dt>Publish rights</dt>
        <dd>
          <span className={`badge ${pub.state === "BLOCKED" ? "badge-bad" : "badge-warn"}`} data-testid="asset-publish" data-state={pub.state}>
            {pub.text}
          </span>
        </dd>
      </dl>
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-f`}>Profile format</label>
          <select id={`${id}-f`} className="select" value={format} disabled={offline || busy} onChange={(e) => setFormat(e.target.value as "short_video" | "long_video")}>
            <option value="short_video">Short video</option>
            <option value="long_video">Long video</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-r`}>Role</label>
          <select id={`${id}-r`} className="select" value={role} disabled={offline || busy} onChange={(e) => setRole(e.target.value as "video" | "cover" | "voiceover")}>
            <option value="cover">Cover</option>
            <option value="video">Video</option>
            <option value="voiceover">Voiceover</option>
          </select>
        </div>
      </div>
      <div className="btn-row">
        <button type="button" className="btn" onClick={validate} disabled={offline || busy} data-testid="asset-validate">
          <Icon name="check" size={14} /> {busy ? "Checking…" : "Check against profile"}
        </button>
      </div>
      {error && <Notice tone="bad">{error}</Notice>}
      {res ? (
        <StoreState r={res} what="Asset validation" contract="GET /sandbox/v1/creative/assets/{sha}/validate?format=&role=" testId="asset-validate-state">
          {(d) => (
            <div className="stack" data-testid="asset-report" data-verdict={d.report.verdict}>
              <p style={{ margin: 0 }}>
                Verdict <strong>{d.report.verdict}</strong> against <code>{d.report.rules_id}</code> ({d.report.rules_status}). Approval effect: <strong>{d.report.approval_effect}</strong> — a PASS approves
                nothing.
              </p>
              <p className="muted small" style={{ margin: 0 }}>
                Violations: {d.report.violations.length ? d.report.violations.join("; ") : "none"} · Unverifiable: {d.report.unverifiable.length ? d.report.unverifiable.join("; ") : "none"} · Checked:{" "}
                {d.report.checked.join(", ") || "none"}
              </p>
            </div>
          )}
        </StoreState>
      ) : null}
    </div>
  );
}

const LIFECYCLE_ACTIONS: { action: LifecycleBody["action"]; label: string; when: AssetLifecycleResponse["asset"]["state"][] }[] = [
  { action: "soft_delete", label: "Soft delete", when: ["ACTIVE"] },
  { action: "restore", label: "Restore", when: ["SOFT_DELETED"] },
  { action: "request_purge", label: "Request purge", when: ["ACTIVE", "SOFT_DELETED", "EXPIRED"] },
];

/**
 * Batch 9: asset lifecycle (GET/POST /creative/assets/{sha}/lifecycle). The backend decides every transition and
 * publish eligibility; a purge is only REQUESTED (physical purge is an owner operation). Disabled offline.
 */
function AssetLifecycle({ sha, brand, offline }: { sha: string; brand: string; offline: boolean }) {
  const [r, setR] = useState<StoreResult<AssetLifecycleResponse> | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function load() {
    setBusy(true);
    setError(null);
    try {
      setR(await creativeApi.lifecycle(brand, sha));
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  async function change(action: LifecycleBody["action"]) {
    setBusy(true);
    setError(null);
    try {
      setR({ state: "OK", data: await creativeApi.lifecycleChange(sha, { action, brand_id: brand, reason: reason.trim() || null }, newKey()) });
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  if (offline) {
    return (
      <p className="muted small" data-testid="asset-lifecycle" data-state="OFFLINE">
        How long a file is kept cannot be changed in the offline demonstration.
      </p>
    );
  }
  const d = r?.state === "OK" ? r.data : null;
  return (
    <div className="stack" data-testid="asset-lifecycle" data-state={d ? d.asset.state : (r?.state ?? "NOT_LOADED")}>
      {!r && (
        <div className="btn-row">
          <button type="button" className="btn btn-sm" onClick={load} disabled={busy} data-testid="asset-lifecycle-load">
            <Icon name="refresh" size={14} /> {busy ? "Loading…" : "Show lifecycle"}
          </button>
        </div>
      )}
      {r?.state === "UNAVAILABLE" && <Notice tone="warn">Lifecycle not available: {r.reason}.</Notice>}
      {r?.state === "STORE_NOT_CONFIGURED" && <Notice tone="warn">Lifecycle not available: the media store is not configured ({r.message}).</Notice>}
      {d && (
        <>
          <p className="small" style={{ margin: 0 }}>
            State <strong data-testid="asset-lifecycle-state">{d.asset.state}</strong> · retention {formatInt(d.asset.retention_days)} days
            {d.asset.expires_at ? ` (expires ${d.asset.expires_at})` : ""} · rights {d.asset.rights_status} · registered by {d.asset.registered_by}
            {d.asset.registered_human ? "" : " (not human)"} · physical purge: {humanize(d.physical_purge ?? "OWNER_OPERATION_PENDING")}
          </p>
          <StorageLine a={d.asset} />
          <p className="small" style={{ margin: 0 }} data-testid="asset-lifecycle-publish" data-status={d.publish.status}>
            Publish eligibility: <span className="badge badge-bad">{d.publish.status}</span> {d.publish.reasons.join("; ")}. Approval effect {d.publish.approval_effect}.
          </p>
          {d.history.length > 0 && (
            <ul className="small muted" style={{ margin: 0 }}>
              {d.history.map((h) => (
                <li key={h.event_id}>
                  {h.event} → {h.state_after} by {h.actor_id}
                  {h.actor_human ? "" : " (not human)"}
                  {h.created_at ? ` at ${h.created_at}` : ""}
                  {h.reason ? `: ${h.reason}` : ""}
                </li>
              ))}
            </ul>
          )}
          <OwnRecordsOnly>
            <div className="row" style={{ flexWrap: "wrap", gap: 8 }}>
              <input aria-label="Lifecycle reason" placeholder="Reason (recorded)" className="input" maxLength={256} value={reason} disabled={busy} onChange={(e) => setReason(e.target.value)} data-testid="asset-lifecycle-reason" />
              {LIFECYCLE_ACTIONS.filter((x) => x.when.includes(d.asset.state)).map((x) => (
                <button key={x.action} type="button" className="btn btn-sm" disabled={busy} onClick={() => change(x.action)} data-testid={`asset-lifecycle-${x.action}`}>
                  {x.label}
                </button>
              ))}
            </div>
          </OwnRecordsOnly>
        </>
      )}
      {error && <Notice tone="bad">{error}</Notice>}
    </div>
  );
}

// ---- Mission 41 lane B (operator OP-12, PROPOSED beyond RC4): the storage backend and provider identities ----------
type StorageRecord = AssetLifecycleResponse["asset"];
const BACKEND_LABEL: Record<LifecycleListResponse["store_backend"], string> = {
  local: "Local content-addressed store",
  s3: "S3-compatible object store",
  cloudinary: "Cloudinary managed media store",
  managed: "Managed media storage", // what a client reads: which service it is, is for the platform
};
const STORAGE_OFFLINE: StoreResult<LifecycleListResponse> = { state: "UNAVAILABLE", reason: "not available in Offline Demo Mode" };
const NO_BRAND_STORAGE: StoreResult<LifecycleListResponse> = { state: "UNAVAILABLE", reason: "no brand in scope" };
const reported = (x: number | null | undefined, unit = "") => (x === null || x === undefined ? "Not reported" : `${formatInt(x)}${unit}`);

/** Synthetic vs real is the provider object's own label: anything stored through a fake/test provider is SYNTHETIC. */
function ObjectLabel({ synthetic }: { synthetic: boolean }) {
  return (
    <span className={`badge ${synthetic ? "badge-warn" : "badge-info"}`} data-testid="storage-object-label" data-synthetic={String(synthetic)}>
      {synthetic ? "SYNTHETIC" : "REAL"}
    </span>
  );
}

/** One asset's storage identity: provider public id + version (never a URL; bytes go through the authorized routes). */
function StorageLine({ a }: { a: StorageRecord }) {
  const o = a.storage_object;
  return (
    <p className="small" style={{ margin: 0 }} data-testid="asset-storage" data-backend={a.backend} data-provider={o?.provider ?? "none"}>
      Stored in <strong>{BACKEND_LABEL[a.backend]}</strong>
      {o ? (
        <>
          {" "}· {o.provider} object <code data-testid="asset-storage-public-id">{o.public_id}</code> version {o.version} ({o.resource_type}, {o.delivery_type} delivery, {formatInt(o.bytes)} bytes
          {o.etag ? `, etag ${o.etag.slice(0, 12)}` : ", etag not reported"}) <ObjectLabel synthetic={o.synthetic} />
        </>
      ) : (
        " · no provider object recorded"
      )}
    </p>
  );
}

function StorageSummary({ d }: { d: LifecycleListResponse }) {
  const objs = d.items.flatMap((a) => (a.storage_object ? [{ a, o: a.storage_object }] : []));
  const synthetic = objs.filter((x) => x.o.synthetic).length;
  const u = d.storage_usage;
  return (
    <div className="stack" data-testid="media-storage-summary" data-backend={d.store_backend}>
      <p style={{ margin: 0 }}>
        System <strong data-testid="media-storage-backend">{BACKEND_LABEL[d.store_backend]}</strong>
        {d.store_backend === "cloudinary"
          ? ": authenticated delivery; PostgreSQL stays authoritative for ownership, lifecycle and rights; every real request needs the live human activation records."
          : "."}
      </p>
      <p className="small muted" style={{ margin: 0 }} data-testid="media-storage-counts">
        {formatInt(d.items.length)} registered asset(s) listed · {formatInt(objs.length)} with a provider object ({formatInt(synthetic)} test data, {formatInt(objs.length - synthetic)} real)
      </p>
      {u ? (
        <dl className="kv" data-testid="media-storage-usage" data-state="RECORDED">
          <dt>Uploads</dt>
          <dd>
            {formatInt(u.uploads)} settled · {formatInt(u.uploads_uncertain)} uncertain outcome(s) (looked up before any retry) · {reported(u.uploaded_bytes, " bytes")}
          </dd>
          <dt>Deliveries through the system</dt>
          <dd>
            {formatInt(u.deliveries)} · {reported(u.delivered_bytes, " bytes")} · {formatInt(u.client_urls_issued)} short-lived client URL(s) issued
          </dd>
          <dt>Stored</dt>
          <dd>
            {formatInt(u.stored_objects)} object(s) · {reported(u.stored_bytes, " bytes")} · {formatInt(u.purges)} operator purge(s)
          </dd>
          <dt>Derived operations</dt>
          <dd>{reported(u.derived_operations)}</dd>
          <dt>Price</dt>
          <dd>
            {humanize(u.price)} · {u.billing_scope}
          </dd>
        </dl>
      ) : (
        <p className="small muted" style={{ margin: 0 }} data-testid="media-storage-usage" data-state="NONE">
          No usage of the managed media storage recorded for this brand.
        </p>
      )}
      {objs.length > 0 && (
        <div className="table-wrap">
          <table>
            <caption>Where each file is kept</caption>
            <thead>
              <tr>
                {["Asset", "Public id", "Version", "Type", "Bytes", "Label", "State"].map((h) => (
                  <th key={h} scope="col">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {objs.slice(0, 25).map(({ a, o }) => {
                return (
                  <tr key={a.sha256} data-testid="storage-object" data-synthetic={String(o.synthetic)}>
                    <th scope="row">
                      <code title={a.sha256}>{shortId(a.sha256, 12)}</code> {a.label || ""}
                    </th>
                    <td>
                      <code>{o.public_id}</code>
                    </td>
                    <td>{o.version}</td>
                    <td>
                      {o.resource_type} / {o.delivery_type}
                    </td>
                    <td>{formatInt(o.bytes)}</td>
                    <td>
                      <ObjectLabel synthetic={o.synthetic} />
                    </td>
                    <td>{a.state}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

/** GET /creative/lifecycle: the brand's storage backend, provider identities and usage (NON_BILLABLE, prices PENDING_OWNER). */
function StorageCard({ mode, brand }: { mode: ApiMode; brand: string }) {
  const offline = mode === "offline-demo";
  const load = useCallback(() => (brand ? creativeApi.lifecycleList(brand) : Promise.resolve(NO_BRAND_STORAGE)), [brand]);
  const res = useConsoleResource<StoreResult<LifecycleListResponse>>(mode, load, STORAGE_OFFLINE);
  const s = res.state;
  return (
    <Card title="Storage" sub="Where the files of this brand are kept. They are opened only through this application, never by a public address." testId="media-storage">
      {offline ? (
        <p className="muted small" data-testid="media-storage-state" data-state="OFFLINE">
          Where files are kept is not part of the offline demonstration.
        </p>
      ) : s.status === "error" && s.error ? (
        <div data-testid="media-storage-state" data-state="ERROR">
          <Notice tone="bad">
            Storage register not available: {s.error.message} (<code>{s.error.error_code}</code>).
          </Notice>
        </div>
      ) : !s.data ? (
        <p className="muted small" data-testid="media-storage-state" data-state="LOADING">
          Loading the storage register…
        </p>
      ) : (
        <StoreState r={s.data} what="The media storage register" contract="GET /sandbox/v1/creative/lifecycle" testId="media-storage-state">
          {(d) => <StorageSummary d={d} />}
        </StoreState>
      )}
    </Card>
  );
}

const PAGE = 25;
const KINDS: Record<string, string> = { "": "All files", image: "Pictures", video: "Videos", audio: "Sound", other: "Texts and records" };

function Library({ r, brand, offline }: { r: StoreResult<CreativeAssetList>; brand: string; offline: boolean }) {
  const [open, setOpen] = useState<string | null>(null);
  const [kind, setKind] = useState("");
  const [shown, setShown] = useState(PAGE);
  const kid = useId();
  const kindOf = (a: StoredAsset) => (["image", "video", "audio"].includes(a.info.kind) ? a.info.kind : "other");
  return (
    <StoreState r={r} what="The media library" contract={C.assets} testId="media-unavailable">
      {(l) =>
        l.items.length === 0 ? (
          <EmptyState icon="box" title="No file yet" testId="media-empty">
            Files appear here as soon as something is made or added for this brand.
          </EmptyState>
        ) : (
          <div className="stack">
            <div className="row" style={{ alignItems: "end", gap: 12 }}>
              <div className="field">
                <label htmlFor={kid}>Kind of file</label>
                <select id={kid} className="select" data-testid="media-kind" value={kind} onChange={(e) => { setKind(e.target.value); setShown(PAGE); }}>
                  {Object.entries(KINDS).map(([k, text]) => <option key={k} value={k}>{text} ({l.items.filter((a) => !k || kindOf(a) === k).length})</option>)}
                </select>
              </div>
            </div>
            {l.items.filter((a) => !kind || kindOf(a) === kind).slice(0, shown).map((a) => (
              <div key={a.sha256} className="stack" data-testid="media-asset" data-sha={a.sha256} data-kind={a.info.kind}>
                <div className="row" style={{ justifyContent: "space-between", gap: 12 }}>
                  <span>
                    <strong>{storedName(a.label)}</strong> <span className="muted small">{[a.info.format === "unknown" ? null : a.info.format, bytesText(a.byte_size), rightsWord(a.provenance.license_status)].filter(Boolean).join(" · ")}</span>
                  </span>
                  <button type="button" className="btn btn-sm" onClick={() => setOpen(open === a.sha256 ? null : a.sha256)} data-testid="media-asset-toggle" aria-expanded={open === a.sha256}>
                    {open === a.sha256 ? "Hide details" : "Show details"}
                  </button>
                </div>
                {open === a.sha256 ? <AssetDetail a={a} brand={brand} offline={offline} /> : null}
              </div>
            ))}
            {l.items.filter((a) => !kind || kindOf(a) === kind).length > shown ? (
              <div>
                <button type="button" className="btn btn-sm" data-testid="media-more" onClick={() => setShown(shown + PAGE)}>Show {PAGE} more</button>
              </div>
            ) : null}
          </div>
        )
      }
    </StoreState>
  );
}

function Profiles({ p }: { p: CreativeProfilesView }) {
  return (
    <div className="stack" data-testid="creative-profiles" data-approved-count={p.approved_count}>
      <Notice tone="warn">
        Status <strong>{p.status}</strong>: these profiles are proposals for the owner, not approvals ({p.approved_count} approved). Values must be verified against the platform&apos;s current published rules.
      </Notice>
      {p.items.length === 0 ? (
        <EmptyState icon="layers" title="No proposed profiles" testId="profiles-empty" />
      ) : (
        <div className="table-wrap">
          <table>
            <caption>Proposed creative profiles (not approved)</caption>
            <thead>
              <tr>
                {["Profile", "Status", "Frame", "FPS", "Container / codecs", "Duration", "Pending owner fields"].map((h) => (
                  <th key={h} scope="col">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {p.items.map((x) => (
                <tr key={x.profile_id} data-testid="creative-profile" data-status={x.status} data-format={x.format}>
                  <th scope="row">
                    <code>{x.profile_id}</code> ({humanize(x.format)})
                  </th>
                  <td>
                    <span className="badge badge-warn">{x.status}</span> {x.approved_by === null ? "not approved" : ""}
                  </td>
                  <td>
                    {x.width}×{x.height} ({x.aspect})
                  </td>
                  <td>{x.fps}</td>
                  <td>
                    {x.container} / {x.video_codec} + {x.audio_codec}
                  </td>
                  <td>
                    {x.min_duration_s ?? 0}–{x.max_duration_s} s
                  </td>
                  <td>{x.pending_owner_fields.join(", ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function SubtitleTool({ brand, offline }: { brand: string; offline: boolean }) {
  const id = useId();
  const [text, setText] = useState("");
  const [format, setFormat] = useState<"srt" | "vtt">("srt");
  const [dur, setDur] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [res, setRes] = useState<SubtitleCheckResponse | null>(null);
  const durN = dur.trim() === "" ? null : Number(dur);
  const errs: string[] = [];
  if (!text.trim()) errs.push("Subtitle text: required");
  if (durN !== null && (!Number.isInteger(durN) || durN < 0)) errs.push("Media duration: a whole number of ms");
  async function run() {
    setBusy(true);
    setError(null);
    setRes(null);
    try {
      setRes(await creativeApi.subtitlesValidate({ brand_id: brand, text, format, media_duration_ms: durN }, newKey()));
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  const dis = offline || busy;
  return (
    <Card title="Subtitle check" sub="Parses SRT/WebVTT text and checks ordering, overlap, cue length, line limits and reading speed. No speech recognition or machine translation." testId="subtitle-tool">
      {offline && <Notice tone="warn">This is not possible in the offline demonstration.</Notice>}
      <div className="form-grid">
        <div className="field span-2">
          <label htmlFor={`${id}-t`}>Subtitle text</label>
          <textarea id={`${id}-t`} className="input" rows={5} value={text} disabled={dis} onChange={(e) => setText(e.target.value)} data-testid="subtitle-text" />
        </div>
        <div className="field">
          <label htmlFor={`${id}-f`}>Format</label>
          <select id={`${id}-f`} className="select" value={format} disabled={dis} onChange={(e) => setFormat(e.target.value as "srt" | "vtt")}>
            <option value="srt">SRT</option>
            <option value="vtt">WebVTT</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-d`}>Media duration in ms (optional)</label>
          <input id={`${id}-d`} className="input" inputMode="numeric" value={dur} disabled={dis} onChange={(e) => setDur(e.target.value)} />
        </div>
      </div>
      <div className="btn-row">
        <button type="button" className="btn btn-primary" onClick={run} disabled={dis || errs.length > 0} data-testid="subtitle-submit">
          <Icon name="check" size={14} /> {busy ? "Checking…" : "Check subtitles"}
        </button>
      </div>
      {error && <Notice tone="bad">{error}</Notice>}
      {res && (
        <Notice tone={res.valid ? "ok" : "warn"}>
          <span data-testid="subtitle-result" data-valid={String(res.valid)}>
            {res.cues} cue(s); {res.valid ? "no problems found" : `${res.errors.length} problem(s): ${res.errors.join("; ")}`}.
          </span>
        </Notice>
      )}
    </Card>
  );
}

function RightsTool({ brand, offline, defaultSha }: { brand: string; offline: boolean; defaultSha: string }) {
  const id = useId();
  const [sha, setSha] = useState(defaultSha);
  const [use, setUse] = useState("youtube");
  const [source, setSource] = useState<MediaSourceKind>("manual_upload");
  const [lic, setLic] = useState<MediaLicenseStatus>("UNKNOWN");
  const [evidence, setEvidence] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [res, setRes] = useState<RightsCheckResponse | null>(null);
  const errs: string[] = [];
  if (!isSha256(sha.trim())) errs.push("Asset hash: 64 lowercase hex characters");
  if (!use.trim() || use.length > 40) errs.push("Use: 1–40 characters");
  async function run() {
    setBusy(true);
    setError(null);
    setRes(null);
    try {
      setRes(
        await creativeApi.rightsCheck(
          {
            brand_id: brand,
            use: use.trim(),
            as_of: nowUtcMs(),
            assets: [{ asset_sha256: sha.trim(), provenance: { source, license_status: lic, license_evidence_ref: evidence.trim() || null, uses: [use.trim()] } }],
          },
          newKey(),
        ),
      );
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  const dis = offline || busy;
  return (
    <Card title="Rights check" sub="Deterministic publish-rights decision for one asset and one use. Anything not provably cleared — UNKNOWN included — is BLOCKED. A check grants nothing." testId="rights-tool">
      {offline && <Notice tone="warn">This is not possible in the offline demonstration.</Notice>}
      <div className="form-grid">
        <div className="field span-2">
          <label htmlFor={`${id}-s`}>Asset checksum</label>
          <input id={`${id}-s`} className="input" maxLength={64} value={sha} disabled={dis} onChange={(e) => setSha(e.target.value)} data-testid="rights-sha" />
        </div>
        <div className="field">
          <label htmlFor={`${id}-u`}>Intended use</label>
          <input id={`${id}-u`} className="input" maxLength={40} value={use} disabled={dis} onChange={(e) => setUse(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-src`}>Source</label>
          <select id={`${id}-src`} className="select" value={source} disabled={dis} onChange={(e) => setSource(e.target.value as MediaSourceKind)}>
            {MEDIA_SOURCE_KINDS.map((s) => (
              <option key={s} value={s}>
                {s === "sandbox_rendered" ? "Made on this server" : humanize(s)}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-l`}>Recorded licence status</label>
          <select id={`${id}-l`} className="select" value={lic} disabled={dis} onChange={(e) => setLic(e.target.value as MediaLicenseStatus)}>
            {MEDIA_LICENSE_STATUSES.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-e`}>Licence evidence reference (optional)</label>
          <input id={`${id}-e`} className="input" maxLength={200} value={evidence} disabled={dis} onChange={(e) => setEvidence(e.target.value)} />
        </div>
      </div>
      <div className="btn-row">
        <button type="button" className="btn btn-primary" onClick={run} disabled={dis || errs.length > 0} data-testid="rights-submit">
          <Icon name="shield" size={14} /> {busy ? "Checking…" : "Check rights"}
        </button>
      </div>
      {error && <Notice tone="bad">{error}</Notice>}
      {res && (
        <div className="stack" data-testid="rights-result" data-all-publishable={String(res.all_publishable)}>
          {res.items.map((d) => (
            <Notice key={d.asset_sha256} tone={d.publishable ? "ok" : "bad"}>
              <code>{shortId(d.asset_sha256, 12)}</code>: <strong>{d.status}</strong>
              {d.reasons.length ? ` — ${d.reasons.join("; ")}` : ""}. A rights decision never publishes anything.
            </Notice>
          ))}
        </div>
      )}
    </Card>
  );
}

export function MediaView({ mode }: { mode: ApiMode }) {
  const offline = mode === "offline-demo";
  const brands = useConsoleResource<BrandList>(mode, sandboxApi.brands, MOCK_WORKFLOW_BRANDS);
  const [chosen, setChosen] = useState("");
  const brand = pickBrand(brands.state.data?.items, chosen);
  const loadAssets = useCallback(() => (brand ? creativeApi.assets(brand) : Promise.resolve(NO_BRAND)), [brand]);
  const assets = useConsoleResource<StoreResult<CreativeAssetList>>(mode, loadAssets, ASSETS_SAMPLE);
  const profiles = useConsoleResource<Optional<CreativeProfilesView>>(mode, creativeApi.profiles, PROFILES_SAMPLE);
  return (
    <ResourceGate resources={[brands, assets]} header={<Header />} loadingLabel="Loading the media library…" rows={2}>
      {() => {
        // Mission 42: every request below names a brand; without one the backend can only refuse them all.
        if (!offline && !brand)
          return (
            <>
              <Header />
              <div className="stack" data-testid="media-no-brand">
                <DevPrincipalSwitch mode={mode} />
                <ScopeRequired missing="brand" />
              </div>
            </>
          );
        const r = assets.state.data as StoreResult<CreativeAssetList>;
        const firstSha = r.state === "OK" ? (r.data.items[0]?.sha256 ?? "") : "";
        return (
          <>
            <Header onRefresh={offline ? undefined : () => [assets, profiles].forEach((x) => x.refresh())} />
            <div className="stack" data-testid="media">
              {offline && <OfflineSampleNotice what="media records" />}
              <DevPrincipalSwitch mode={mode} />
              <BrandSelect id="media-brand" brands={brands.state.data?.items ?? []} value={brand} onChange={setChosen} />
              <Notice tone="info" icon="info">
                <span data-testid="media-render-scope">
                  Only stored files are listed. Pictures, videos and sound have a preview; the check of a file reads its description and does not play it.
                </span>
              </Notice>
              <OwnRecordsOnly>
                <RenderPanel mode={mode} brand={brand} onRendered={assets.refresh} storeNotConfigured={r.state === "STORE_NOT_CONFIGURED" ? r.message : null} />
              </OwnRecordsOnly>
              <Card title="Library" sub="The stored files of the brand." testId="media-library">
                <div data-testid="media-library-state" data-state={r.state}>
                  <Library r={r} brand={brand} offline={offline} />
                </div>
              </Card>
              <StorageCard key={brand} mode={mode} brand={brand} />
              <Card title="Creative profiles" sub="YouTube Shorts and long-form profiles." testId="media-profiles" badge={<span className="badge badge-warn">PROPOSED</span>}>
                <SectionState state={profiles.state} retry={profiles.retry} what="Creative profiles" contract={C.profiles} testId="profiles-state">
                  {(p) => <Profiles p={p} />}
                </SectionState>
              </Card>
              <MediaCatalog mode={mode} brand={brand} />
              <OwnRecordsOnly>
                <MediaTools key={brand} mode={mode} brand={brand} />
                <SubtitleTool brand={brand} offline={offline} />
                <RightsTool key={firstSha} brand={brand} offline={offline} defaultSha={firstSha} />
              </OwnRecordsOnly>
            </div>
          </>
        );
      }}
    </ResourceGate>
  );
}
