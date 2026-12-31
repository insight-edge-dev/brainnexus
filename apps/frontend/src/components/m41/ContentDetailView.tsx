"use client";

/**
 * Mission 41 lane A (operator-approved, beyond RC4: OP-03/OP-04): one content item in the Content Command Center.
 *
 * Shows the item's versions, its stage timeline (real timestamps, errors, retry state, the next required action),
 * previews of the selected version's media (full image, carousel slides, video and audio with seeking), the script and
 * captions, quality checks, the approval and its sign-offs, the schedule and an honest publication state.
 *
 * Every control calls an existing, validated backend path and is disabled with the backend's own reason when this
 * principal may not use it: approve / reject / request revision (the one approval decision path: separation of
 * duties, asset hash, content version), regenerate (a new production run, version n+1), resume (the run requester's
 * production advance) and retry (the automation retry path). The backend re-checks everything.
 */
import { usdText } from "../../lib/executions-client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from "react";
import type { ContentAsset, ContentItemDetail, ContentPhase, ContentPhaseOutput, PassportView } from "../../contracts/generated";
import { LifecycleBadge } from "../m44/LifecycleBadge";
import {
  CONTENT_ERROR_TEXT,
  contentApi,
  nextVersionApi,
  contentMediaUrl,
  contentPackageUrl,
  durationText,
  isProducing,
  slides as slidesOf,
  stageBadgeClass,
  versionAssets,
} from "../../lib/content-client";
import { captionFile } from "../../lib/captions";
import { formatUtc, humanize, platformLabel, relativeTime, shortId } from "../../lib/format";
import { automationHref } from "../../lib/multiclient-client";
import { useTrail } from "../shell/Trail";
import { roleName } from "../../lib/media-library-client";
import type { ApiMode } from "../../lib/mode";
import { automationsApi, intentKey, microcredits, registerErrorText } from "../../lib/multiclient-client";
import { productionApi } from "../../lib/production-client";
import { libraryHref } from "../../lib/run-files";
import { missingScope } from "../../lib/scope-required";
import { usePoll } from "../../lib/use-poll";
import { statusOf } from "../../lib/media-status";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ConnectedOnly, ReasonDialog, RoleNote, useAction } from "../m37/common";
import { ScopeRequired } from "../ScopeRequired";
import { MediaBadge } from "../m44/MediaBadge";
import { CorrectionPanel } from "../m45/Corrections";
import { DerivedPanel } from "../m45/DerivedPanel";
import { FeedbackPanel } from "../m45/FeedbackPanel";
import { NativePanel } from "../m45/NativePanel";
import { PieceReview } from "../m47/PieceReview";
import { ApprovalChecks, PassportPanel } from "../m45/PassportPanel";
import { RelatedPanel } from "../m45/RelatedPanel";
import { openChecks, passportApi } from "../../lib/passport-client";
import { withoutCodes } from "../../lib/plain-text";
import { metricText } from "../m39/YouTubeAnalyticsPanel";
import { PlanWhatsApp } from "../m44/PlanWhatsApp";
import { YT_METRIC_LABEL, figureAge } from "../../lib/publishing-client";
import { PlanYouTube } from "../m44/PlanYouTube";
import { PlanChannel } from "../channels/PlanChannel";
import { ProgressBadge } from "../m44/ProgressBadge";
import { ProviderOrders } from "../m44/ProviderOrders";
import { StoryboardPanel } from "../m44/Storyboard";
import { LifecycleStrip } from "../m43/Lifecycle";
import { WHY_NOT_DECIDE } from "../../lib/who-decides";
import { decisionHref } from "../../lib/work-client";
import { PieceControl } from "../m45/PieceControl";
import { ContactSheet, FileView, Lightbox, isTextMime, useSwipe, type ViewerItem } from "../m43/MediaViewer";
import { PieceKeeping } from "../m45/PieceKeeping";
import { PieceSources } from "../m45/PieceSources";
import { PieceTrace } from "../m45/PieceTrace";
import { RealRun } from "../m45/RealRun";
import { ForTechnicians, StoredReason } from "../m45/StoredReason";
import { useShellStatus } from "../shell/ShellStatus";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Icon } from "../ui/Icon";
import { EmptyState, Notice, PageHeader } from "../ui/primitives";
import { Kv, SectionGate } from "./common";

registerErrorText(CONTENT_ERROR_TEXT);

type Tab = "preview" | "script" | "sources" | "timeline" | "quality" | "passport" | "platforms" | "languages" | "related" | "corrections" | "feedback" | "versions" | "history";
const TABS: { key: Tab; label: string }[] = [
  { key: "preview", label: "Preview" },
  { key: "script", label: "Script & captions" },
  { key: "sources", label: "Sources" },
  { key: "timeline", label: "Timeline" },
  { key: "quality", label: "Quality" },
  { key: "passport", label: "Passport" },
  { key: "platforms", label: "Platform versions" },
  { key: "languages", label: "Languages & Shorts" },
  { key: "related", label: "Related" },
  { key: "corrections", label: "Corrections" },
  { key: "feedback", label: "Feedback" },
  { key: "versions", label: "Versions" },
  { key: "history", label: "Revisions" },
];
/** Where the outputs of a lifecycle phase are on this page. Approval, schedule and receipts have their own cards. */
const OUTPUT_TAB: Partial<Record<ContentPhaseOutput["kind"], Tab>> = { media: "preview", script: "script", quality: "quality", research: "sources" };
const OUTPUT_CARD: Partial<Record<ContentPhaseOutput["kind"], string>> = { approval: "content-approval-h", schedule: "content-schedule-h", publication: "content-schedule-h", performance: "content-schedule-h" };
type Dialog = "approve" | "reject" | "revision" | "regenerate" | "resume" | "retry";

export function ContentDetailView({ mode, contentId, tenant, version, startTab }: { mode: ApiMode; contentId: string; tenant: string | null; version: number | null; startTab: string | null }) {
  if (mode !== "connected-sandbox") {
    return (
      <>
        <PageHeader eyebrow="Content Command Center" title="Content item" />
        <ConnectedOnly what="The Content Command Center" />
      </>
    );
  }
  return <Detail mode={mode} contentId={contentId} tenant={tenant} initialVersion={version} startTab={startTab} />;
}

function Detail({ mode, contentId, tenant, initialVersion, startTab }: { mode: ApiMode; contentId: string; tenant: string | null; initialVersion: number | null; startTab: string | null }) {
  const [version, setVersion] = useState<number | null>(initialVersion);
  const [tab, setTab] = useState<Tab>(TABS.find((t) => t.key === startTab)?.key ?? "preview");
  const [focus, setFocus] = useState<string | null>(null);
  const load = useCallback(() => contentApi.get(contentId, tenant, version), [contentId, tenant, version]);
  const detail = useSandbox<ContentItemDetail>(mode, load);
  const at = detail.state.data;
  useTrail(at ? [
    at.client_name && { level: "client", label: at.client_name, href: `/platform/clients/${encodeURIComponent(at.tenant_id)}` },
    at.brand_id && { level: "brand", label: at.brand_name ?? at.brand_id, href: `/content?${tenant ? `client=${encodeURIComponent(tenant)}&` : ""}brand=${encodeURIComponent(at.brand_id)}` },
    at.property_id && { level: "property", label: at.property_id },
    at.platform && { level: "platform", label: platformLabel(at.platform) },
    at.automation && { level: "workflow", label: at.automation.name ?? shortId(at.automation.automation_id), href: automationHref(at.automation.automation_id, tenant) },
    { level: "task", label: at.title },
  ] : []);

  const choose = useCallback(
    (v: number | null) => {
      setVersion(v);
      const p = new URLSearchParams();
      if (tenant) p.set("tenant", tenant);
      if (v) p.set("version", String(v));
      const s = p.toString();
      window.history.replaceState(null, "", `/content/${encodeURIComponent(contentId)}${s ? `?${s}` : ""}`);
    },
    [contentId, tenant],
  );

  const openOutput = useCallback((o: ContentPhaseOutput) => {
    const t = OUTPUT_TAB[o.kind];
    if (t) {
      setTab(t);
      setFocus(o.assets[0] ?? null);
    }
    document.getElementById(t ? "content-sections" : (OUTPUT_CARD[o.kind] ?? "content-sections"))?.scrollIntoView({ block: "start" });
  }, []);

  const router = useRouter();
  // A link may name the piece by one of its runs; the address then takes the name of the piece itself.
  const named = at?.content_id;
  useEffect(() => {
    if (named && named !== contentId) router.replace(`/content/${encodeURIComponent(named)}${window.location.search}`);
  }, [named, contentId, router]);
  const readOnly = useShellStatus().portal.data?.client_role === "client_viewer";
  usePoll(detail.poll, tenant ? 20_000 : 5_000, isProducing(detail.state.data?.status) && !version);
  // Mission 42: a link without ?tenant= opened by a platform administrator; the chosen client goes into the address.
  if (missingScope(detail.state.error) === "client") {
    const use = (t: string) => {
      const p = new URLSearchParams({ tenant: t });
      if (version) p.set("version", String(version));
      router.replace(`/content/${encodeURIComponent(contentId)}?${p.toString()}`);
    };
    return <ScopeRequired missing="client" error={detail.state.error} onUse={use} />;
  }

  const back = (
    <Link className="btn" href="/content" data-testid="content-back">
      <Icon name="arrow" size={15} /> All content
    </Link>
  );
  return (
    <SectionGate state={detail.state} retry={detail.retry} what="Content item" testId="content-detail-state" rows={3}>
      {(d) => (
        <div className="stack" data-testid="content-detail" data-content-id={d.content_id} data-status={d.status} data-version={d.selected_version}>
          <PageHeader
            eyebrow={d.client_name ?? "Content"}
            title={d.title}
            subtitle={
              <>
                {d.format_label ?? "Format not reported"} · {d.brand_name ?? d.brand_id ?? "brand not reported"}
                {d.destination ? ` · ${d.destination.label ?? d.destination.id} (${d.destination.platform ? platformLabel(d.destination.platform) : "platform not reported"})` : " · destination not reported"}
                {d.automation ? ` · automation ${d.automation.name ?? shortId(d.automation.automation_id)}` : " · started manually"}
              </>
            }
            actions={back}
          />
          <StatusCard d={d} tenant={tenant} onVersion={choose} />
          <section className="card card-pad" aria-label="Lifecycle">
            <LifecycleStrip itemId={contentId} tenant={tenant} version={version} onOutput={openOutput} onChange={detail.refresh} stamp={d.status} />
          </section>
          <div className="grid grid-main">
            <div className="stack" id="content-sections">
              <div className="tabs" role="tablist" aria-label="Content sections" data-testid="content-tabs" style={{ flexWrap: "wrap" }}>
                {TABS.map((t) => (
                  <button key={t.key} type="button" role="tab" className="tab" aria-selected={tab === t.key} data-testid={`content-tab-${t.key}`} onClick={() => setTab(t.key)}>
                    {t.label}
                  </button>
                ))}
              </div>
              <div role="tabpanel" data-testid={`content-panel-${tab}`}>
                {tab === "preview" ? <PreviewPanel key={`${d.content_id}:${d.selected_version}:${focus ?? ""}`} mode={mode} d={d} tenant={tenant} initial={focus} /> : null}
                {tab === "script" ? <ScriptPanel d={d} /> : null}
                {tab === "sources" ? (
                  <div className="stack">
                    <PieceSources d={d} />
                    {d.about.internal ? <PieceTrace mode={mode} contentId={d.content_id} tenant={tenant} stamp={`${d.versions_count}:${d.status}`} /> : null}
                  </div>
                ) : null}
                {tab === "timeline" ? <TimelinePanel d={d} /> : null}
                {tab === "quality" ? <QualityPanel d={d} /> : null}
                {tab === "passport" ? (
                  <div className="stack">
                    <PassportPanel mode={mode} contentId={d.content_id} tenant={tenant} stamp={`${d.versions_count}:${d.status}`} />
                    {d.production_run_id ? <PieceReview mode={mode} run={d.production_run_id} tenant={tenant} stamp={`${d.versions_count}:${d.status}`} /> : null}
                  </div>
                ) : null}
                {tab === "platforms" ? <NativePanel mode={mode} contentId={d.content_id} brandId={d.brand_id} tenant={tenant} /> : null}
                {tab === "languages" ? <DerivedPanel mode={mode} contentId={d.content_id} tenant={tenant} /> : null}
                {tab === "related" ? <RelatedPanel mode={mode} contentId={d.content_id} tenant={tenant} /> : null}
                {tab === "corrections" ? <CorrectionPanel mode={mode} contentId={d.content_id} tenant={tenant} onChange={detail.refresh} /> : null}
                {tab === "feedback" ? <FeedbackPanel mode={mode} contentId={d.content_id} tenant={tenant} /> : null}
                {tab === "versions" ? <VersionsPanel mode={mode} d={d} tenant={tenant} onVersion={choose} /> : null}
                {tab === "history" ? <HistoryPanel d={d} /> : null}
              </div>
            </div>
            <div className="stack">
              <ActionsCard d={d} tenant={tenant} onDone={detail.refresh} onVersion={choose} />
              {readOnly ? null : <PieceControl mode={mode} contentId={d.content_id} tenant={tenant} stamp={`${d.versions_count}/${d.status}/${d.approval_id ?? ""}`} onChange={() => (choose(null), detail.refresh())} />}
              <ApprovalCard d={d} tenant={tenant} />
              <ScheduleCard d={d} own={!tenant} onDone={detail.refresh} />
              <DetailsCard d={d} tenant={tenant} />
              <AboutCard d={d} />
            </div>
          </div>
        </div>
      )}
    </SectionGate>
  );
}

// ---- status -------------------------------------------------------------------------------------------------------
function StatusCard({ d, tenant, onVersion }: { d: ContentItemDetail; tenant: string | null; onVersion: (v: number | null) => void }) {
  const latest = d.selected_version === d.versions_count;
  return (
    <section className="card card-pad" data-testid="content-status" aria-label="Lifecycle status">
      <div className="row" style={{ justifyContent: "space-between", gap: "1rem", flexWrap: "wrap" }}>
        <div className="stack" style={{ gap: "0.35rem", minWidth: 0 }}>
          <div className="row" style={{ gap: "0.5rem", flexWrap: "wrap" }}>
            <LifecycleBadge status={d.selected_status} label={d.selected_status_label} testId="content-status-badge" />
            {latest ? <ProgressBadge p={d.publication_progress} /> : null}
            {d.stalled && latest ? <span className="badge badge-warn">stalled</span> : null}
            <MediaBadge of={d} long />
            <span className="small muted">
              Version {d.selected_version} of {d.versions_count}
              {latest ? " (current)" : ""}
            </span>
          </div>
          <p style={{ margin: 0 }} data-testid="content-status-reason">
            {d.selected_reason_text ?? d.selected_status_reason}
          </p>
          {latest && isProducing(d.selected_status) ? (
            <p className="small" style={{ margin: 0 }} role="status" data-testid="content-producing">
              <span className="spinner" aria-hidden="true" /> This version is being produced. The page follows by itself; you can leave it and come back.{" "}
              {d.links.execution ? <Link href={`${d.links.execution}${tenant ? `?tenant=${encodeURIComponent(tenant)}` : ""}`}>Watch it live</Link> : null}
            </p>
          ) : null}
          {d.selected_required_action ? (
            <p className="small" style={{ margin: 0 }} data-testid="content-required-action">
              <Icon name="arrow" size={13} /> <strong>Next:</strong> {d.selected_next_step ?? d.selected_required_action}
            </p>
          ) : null}
        </div>
        {d.versions_count > 1 ? (
          <div className="tabs" role="tablist" aria-label="Version" data-testid="content-version-switch" style={{ flexWrap: "wrap" }}>
            {d.versions.map((v) => (
              <button key={v.version} type="button" role="tab" className="tab" aria-selected={v.version === d.selected_version} onClick={() => onVersion(v.version === d.versions_count ? null : v.version)} data-testid={`content-version-${v.version}`}>
                v{v.version}
              </button>
            ))}
          </div>
        ) : null}
      </div>
      {d.selected_status === "scheduled" || d.selected_status === "approved" ? (
        <div className="mt-2">
          <Notice tone="info">
            Scheduled is not published. {d.publication_note}
          </Notice>
        </div>
      ) : null}
      {!latest ? (
        <div className="mt-2">
          <Notice tone="warn">
            You are viewing an earlier version. Actions apply to the current version only.{" "}
            <button type="button" className="btn btn-sm" onClick={() => onVersion(null)} data-testid="content-version-current">
              View the current version
            </button>
          </Notice>
        </div>
      ) : null}
    </section>
  );
}

// ---- preview ------------------------------------------------------------------------------------------------------
function assetLabel(a: ContentAsset): string {
  if (a.slide_index !== null) return `Slide ${a.slide_index}`;
  return a.role ? roleName(a.role) : humanize(a.kind);
}

/** The still shown before the video plays: the rendered poster frame, else a thumbnail of the same orientation. */
function posterOf(assets: readonly ContentAsset[], video: ContentAsset): ContentAsset | undefined {
  const stills = assets.filter((a) => a.kind === "image" && a.previewable && a.slide_index === null);
  const tall = (a: ContentAsset) => (a.height ?? 0) > (a.width ?? 0);
  return stills.find((a) => a.role === "poster") ?? stills.find((a) => (a.role ?? "").startsWith("thumbnail") && tall(a) === tall(video));
}

function viewerItem(d: ContentItemDetail, a: ContentAsset, tenant: string | null, assets: readonly ContentAsset[]): ViewerItem {
  const still = a.kind === "video" ? posterOf(assets, a) : undefined;
  const words = a.kind === "video" || a.kind === "audio" ? captionFile(assets) : null;
  return {
    id: a.sha256,
    label: `${assetLabel(a)} of ${d.title}`,
    kind: a.kind,
    mime: a.mime_type,
    url: a.previewable ? contentMediaUrl(d.content_id, a.sha256, "preview", tenant) : null,
    downloadUrl: contentMediaUrl(d.content_id, a.sha256, "download", tenant),
    poster: still ? contentMediaUrl(d.content_id, still.sha256, "preview", tenant) : null,
    loadText: () => contentApi.text(d.content_id, a.sha256, tenant),
    captions: words ? { label: "Captions", load: () => contentApi.text(d.content_id, words.sha256, tenant) } : null,
    media_status: a.media_status,
    synthetic: a.synthetic,
  };
}

/** Moves the player to a second, also when the video is only now being shown, and says which second is on screen. */
function usePlayer() {
  const box = useRef<HTMLDivElement>(null);
  const wanted = useRef<{ url: string; at: number } | null>(null);
  const [second, setSecond] = useState<number | null>(null);
  const go = useCallback(() => {
    const v = box.current?.querySelector("video");
    if (!v || !wanted.current || v.getAttribute("src") !== wanted.current.url || v.readyState < 1) return;
    v.currentTime = wanted.current.at;
    wanted.current = null;
  }, []);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const tick = (e: Event) => setSecond(Math.floor((e.target as HTMLMediaElement).currentTime * 10) / 10);
    // Media events do not bubble: they are caught on their way down.
    el.addEventListener("loadedmetadata", go, true);
    for (const n of ["timeupdate", "seeked"]) el.addEventListener(n, tick, true);
    return () => {
      el.removeEventListener("loadedmetadata", go, true);
      for (const n of ["timeupdate", "seeked"]) el.removeEventListener(n, tick, true);
    };
  }, [go]);
  const seek = useCallback(
    (url: string, at: number) => {
      wanted.current = { url, at };
      setSecond(at);
      go();
      box.current?.scrollIntoView({ block: "nearest" });
    },
    [go],
  );
  return { box, second, seek };
}

/** `mode`: given where the storyboard belongs under the files (the piece's own page and the approval), left out in a quick look. */
export function PreviewPanel({ mode, d, tenant, initial = null }: { mode?: ApiMode; d: ContentItemDetail; tenant: string | null; initial?: string | null }) {
  const assets = useMemo(() => versionAssets(d.assets, d.selected_version), [d.assets, d.selected_version]);
  const deck = useMemo(() => slidesOf(assets), [assets]);
  // The caller keys this panel by item and version, so the selection starts fresh for each version.
  const [current, setCurrent] = useState<string | null>(() => (deck.length > 1 && deck.some((a) => a.sha256 === initial) ? null : initial));
  const [slide, setSlide] = useState(() => Math.max(0, deck.findIndex((a) => a.sha256 === initial)));
  const [large, setLarge] = useState<number | null>(null);
  const [screen, setScreen] = useState(false);
  const t = tenant;
  const items = useMemo(() => new Map(assets.map((a) => [a.sha256, viewerItem(d, a, t, assets)])), [assets, d, t]);
  const gallery = useMemo(() => assets.filter((a) => a.previewable && a.kind !== "subtitle").map((a) => items.get(a.sha256) as ViewerItem), [assets, items]);
  const sheet = useMemo(() => deck.map((a) => ({ ...(items.get(a.sha256) as ViewerItem), label: assetLabel(a) })), [deck, items]);
  const toSlide = (i: number) => {
    setCurrent(null);
    setSlide(Math.max(0, Math.min(deck.length - 1, i)));
  };
  const swipe = useSwipe((by) => toSlide(slide + by));
  const { box, second, seek: moveTo } = usePlayer();
  if (assets.length === 0) {
    return (
      <div className="card">
        <EmptyState title="No media for this version" testId="content-preview-empty">
          {d.production_run_id
            ? "The run has not rendered media yet, or the stages that produce it are held: see the timeline."
            : "This version never started a production run, so no media exists (see the timeline and the retry state)."}
        </EmptyState>
      </div>
    );
  }
  const carousel = deck.length > 1;
  const picked = current ? (assets.find((a) => a.sha256 === current) ?? null) : null;
  const shown = picked ?? (carousel ? deck[Math.min(slide, deck.length - 1)] : (assets.find((a) => a.role === "video") ?? assets.find((a) => a.previewable) ?? assets[0]));
  const inGallery = gallery.findIndex((g) => g.id === shown.sha256);
  const openLarge = (whole: boolean) => {
    setScreen(whole);
    setLarge(inGallery);
  };
  const keys = (e: KeyboardEvent) => {
    if (!carousel || (e.target as HTMLElement).closest("video, audio, pre, dialog") || (e.key !== "ArrowRight" && e.key !== "ArrowLeft")) return;
    e.preventDefault();
    toSlide(slide + (e.key === "ArrowRight" ? 1 : -1));
  };
  const video = assets.find((a) => a.role === "video" && a.previewable) ?? assets.find((a) => a.kind === "video" && a.previewable);
  const seek = (s: number) => {
    const url = video ? items.get(video.sha256)?.url : null;
    if (!video || !url) return;
    setCurrent(video.sha256);
    moveTo(url, s);
  };
  const files = (
    <div className="card" data-testid="content-preview" ref={box}>
      <div className="card-head">
        <h2>{carousel ? "Carousel" : "Preview"}</h2>
        <span className="small muted">
          {assets.length} file{assets.length === 1 ? "" : "s"} <MediaBadge of={d} long />
        </span>
        <a className="btn btn-sm" href={contentPackageUrl(d.content_id, t, d.selected_version) ?? undefined} download data-testid="content-package-download">
          Download all (zip)
        </a>
      </div>
      <div className="card-body stack">
        <div {...(carousel ? swipe : {})} onKeyDown={keys}>
          <FileView key={shown.sha256} item={items.get(shown.sha256) as ViewerItem} onOpen={() => openLarge(false)} />
        </div>
        {inGallery >= 0 ? (
          <div className="btn-row">
            <button type="button" className="btn btn-sm" onClick={() => openLarge(false)} data-testid="content-larger">
              Larger
            </button>
            <button type="button" className="btn btn-sm" onClick={() => openLarge(true)} data-testid="content-full-screen">
              Full screen
            </button>
          </div>
        ) : null}
        {large !== null && large >= 0 ? <Lightbox items={gallery} index={large} onIndex={setLarge} onClose={() => setLarge(null)} full={screen} /> : null}
        {carousel ? (
          <div className="row" style={{ justifyContent: "space-between" }} role="group" aria-label="Slides" onKeyDown={keys} data-testid="content-carousel">
            <button type="button" className="btn btn-sm" disabled={!picked && slide <= 0} onClick={() => toSlide(picked ? slide : slide - 1)} data-testid="content-slide-prev">
              Previous slide
            </button>
            <span className="small" data-testid="content-slide-position">
              {picked ? `Showing ${assetLabel(picked).toLowerCase()} · ` : ""}Slide {Math.min(slide, deck.length - 1) + 1} of {deck.length}
            </span>
            <button type="button" className="btn btn-sm" disabled={!picked && slide >= deck.length - 1} onClick={() => toSlide(picked ? slide : slide + 1)} data-testid="content-slide-next">
              Next slide
            </button>
          </div>
        ) : null}
        {carousel ? <ContactSheet items={sheet} current={shown.sha256} onPick={toSlide} /> : null}
        <div className="table-wrap">
          <table data-testid="content-assets">
            <thead>
              <tr>
                <th scope="col">Asset</th>
                <th scope="col">Type</th>
                <th scope="col">Size</th>
                <th scope="col">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {assets.map((a) => {
                const dl = contentMediaUrl(d.content_id, a.sha256, "download", t);
                return (
                  <tr key={a.sha256} data-testid="content-asset" data-sha={a.sha256} data-kind={a.kind} aria-current={a.sha256 === shown.sha256 ? "true" : undefined}>
                    <td>
                      <div className="cell-title">{assetLabel(a)}</div>
                      <div className="cell-sub">
                        {humanize(a.stage_key)} <MediaBadge of={a} />
                      </div>
                    </td>
                    <td>
                      {humanize(a.kind)}
                      <div className="cell-sub">{a.mime_type ?? "mime not reported"}</div>
                      <div className="cell-sub mono" title={a.sha256}>
                        {shortId(a.sha256, 8)}
                      </div>
                    </td>
                    <td className="nowrap">
                      {a.width && a.height ? `${a.width}×${a.height}` : a.kind === "image" || a.kind === "video" ? "dimensions not reported" : null}
                      <div className="cell-sub">{a.duration_ms !== null ? durationText(a.duration_ms) : ""}</div>
                    </td>
                    <td className="nowrap">
                      <span className="btn-row">
                        {a.previewable || isTextMime(a.mime_type) ? (
                          <button
                            type="button"
                            className="btn btn-sm"
                            onClick={() => (carousel && a.slide_index !== null ? toSlide(deck.findIndex((s) => s.sha256 === a.sha256)) : setCurrent(a.sha256))}
                            data-testid="content-asset-view"
                          >
                            View
                          </button>
                        ) : null}
                        {dl ? (
                          <a className="btn btn-sm" href={dl} download data-testid="content-asset-download">
                            <Icon name="arrow" size={13} /> Download
                          </a>
                        ) : null}
                        <Link className="btn btn-sm" href={libraryHref(a.sha256, t, d.brand_id)} data-testid="content-asset-library">
                          Library
                        </Link>
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
  if (!mode) return files;
  return (
    <div className="stack">
      {files}
      <StoryboardPanel mode={mode} contentId={d.content_id} tenant={tenant} version={d.selected_version} stamp={d.selected_status} video={!!video} second={shown.sha256 === video?.sha256 ? second : null} onSeek={seek} />
    </div>
  );
}

// ---- script -------------------------------------------------------------------------------------------------------
function ScriptPanel({ d }: { d: ContentItemDetail }) {
  const s = d.script;
  if (!s) {
    return (
      <div className="card">
        <EmptyState title="No script for this version" testId="content-script-empty">
          The script is written by the generation stage; this version has not reached it (or never started a production run).
        </EmptyState>
      </div>
    );
  }
  return (
    <div className="card" data-testid="content-script">
      <div className="card-head">
        <h2>{s.title ?? "Script"}</h2>
        <span className="small muted">
          {s.chars} characters{s.truncated ? " (shown truncated)" : ""} · {s.synthetic ? "test output" : "generated"}
        </span>
      </div>
      <div className="card-body stack">
        <pre className="mono" style={{ whiteSpace: "pre-wrap", margin: 0, fontSize: "0.85rem", lineHeight: 1.5 }} data-testid="content-script-text">
          {s.text || "The script is empty."}
        </pre>
        {s.measured_link ? (
          <p className="small" data-testid="content-script-link" data-code={s.measured_link.code}>
            {s.measured_link.text} {s.measured_link.page ? <span className="mono">{s.measured_link.page}</span> : null}
            {["NO_PAGE", "NOT_FITTING", "SWITCHED_OFF"].includes(s.measured_link.code) ? <Link href="/policy">Open consent and pages</Link> : null}
          </p>
        ) : null}
        <dl className="kv">
          <Kv label="Caption" value={s.caption} testId="content-script-caption" />
          <Kv label="Metadata title" value={s.metadata_title} />
          <Kv label="Description" value={s.metadata_description} />
          <Kv label="Tags" value={s.tags.length ? s.tags.join(", ") : null} />
          <Kv label="Alt text" value={s.alt_texts.length ? s.alt_texts.join(" · ") : null} />
                    <Kv label="Checksum" value={s.payload_sha256 ? shortId(s.payload_sha256, 16) : null} mono />
        </dl>
      </div>
    </div>
  );
}

// ---- timeline -----------------------------------------------------------------------------------------------------
function PhaseRow({ p }: { p: ContentPhase }) {
  return (
    <li className="list-row" style={{ alignItems: "flex-start" }} data-testid="content-phase" data-phase={p.key} data-status={p.status}>
      <span className={`badge ${stageBadgeClass(p.status)}`} style={{ minWidth: 88, justifyContent: "center" }}>
        {humanize(p.status.toLowerCase())}
      </span>
      <div className="grow stack" style={{ gap: "0.3rem" }}>
        <strong>{p.name}</strong>
        <span className="small muted">
          {p.started_at ? `started ${formatUtc(p.started_at)}` : "not started"}
          {p.finished_at ? ` · finished ${formatUtc(p.finished_at)}` : ""}
          {p.duration_ms !== null ? ` · ${durationText(p.duration_ms)}` : ""}
        </span>
        {p.reason ? <div className="small"><StoredReason text={p.reason} /></div> : null}
        {p.errors.map((e) => (
          <div key={`${e.stage_index}-${e.code}`} className="notice bad" data-testid="content-phase-error">
            <Icon name="alert" size={14} />
            <div className="small">
              <StoredReason text={e.message} />
              {e.code && !e.message.includes(e.code) ? <ForTechnicians text={`Step ${e.stage_index}: ${e.code}`} /> : null}
              {e.recovery ? <div>What to do: {e.recovery}</div> : null}
              <div className="muted">{e.recoverable ? "Recoverable" : "Not recoverable"}</div>
            </div>
          </div>
        ))}
        {p.events.length ? (
          <ul className="small" style={{ margin: 0, paddingLeft: "1rem" }}>
            {p.events.map((e, i) => (
              <li key={`${e.kind}-${i}`}>
                {humanize(e.kind)}
                {e.at ? ` · ${formatUtc(e.at)}` : ""}
                {e.detail ? ` · ${e.detail}` : ""}
              </li>
            ))}
          </ul>
        ) : null}
        {p.stages.length ? (
          <details>
            <summary className="small">{p.stages.length} stage(s)</summary>
            <ul className="small" style={{ margin: 0, paddingLeft: "1rem" }}>
              {p.stages.map((s) => (
                <li key={s.index}>
                  [{s.index}] {s.name}: {s.status}
                  {s.reason ? <> · <StoredReason text={s.reason} /></> : null}
                </li>
              ))}
            </ul>
          </details>
        ) : null}
      </div>
    </li>
  );
}

function TimelinePanel({ d }: { d: ContentItemDetail }) {
  return (
    <div className="card" data-testid="content-timeline">
      <div className="card-head">
        <h2>Timeline</h2>
        <span className="small muted">Real stage timestamps and errors of version {d.selected_version}.</span>
      </div>
      {d.retry.automation_run_id ? (
        <div className="card-body" data-testid="content-retry">
          <Notice tone={d.retry.retryable ? "warn" : "info"}>
            Automation run attempt {d.retry.attempt ?? "not reported"} of {d.retry.max_attempts ?? "not reported"} · {d.retry.automation_status ?? "status not reported"}
            {d.retry.retryable ? " · can be retried" : ""}
            {d.retry.error ? <div><StoredReason text={d.retry.error} /></div> : null}
          </Notice>
        </div>
      ) : null}
      <ul className="list" style={{ listStyle: "none", margin: 0, padding: 0 }}>
        {d.timeline.map((p) => (
          <PhaseRow key={p.key} p={p} />
        ))}
      </ul>
    </div>
  );
}

// ---- quality ------------------------------------------------------------------------------------------------------
function QualityPanel({ d }: { d: ContentItemDetail }) {
  const q = d.quality;
  return (
    <div className="card" data-testid="content-quality">
      <div className="card-head">
        <h2>Quality</h2>
        <span className="small muted">{q.note}</span>
      </div>
      <div className="card-body stack">
        <dl className="kv">
          <Kv label="Evaluation" value={q.evaluation_status && (JUDGED[q.evaluation_status] ?? humanize(q.evaluation_status.toLowerCase()))} testId="content-quality-status" />
          <Kv label="Evaluation note" value={q.evaluation_reason} />
          <Kv label="Package complete" value={q.package_complete === null ? null : q.package_complete ? "yes" : "no"} testId="content-quality-package" />
          <Kv label="Missing" value={q.package_missing.length ? q.package_missing.map(checkName).join(", ") : "none"} />
          <Kv label="Failing" value={q.package_failing.length ? q.package_failing.map(checkName).join(", ") : "none"} />
        </dl>
        {q.scores.length ? (
          <div className="table-wrap fits">
            <table className="data-table" data-testid="content-quality-scores">
              <caption className="small muted">Advisory scores (never a gate or an approval)</caption>
              <thead>
                <tr>
                  <th scope="col">Criterion</th>
                  <th scope="col">Score</th>
                </tr>
              </thead>
              <tbody>
                {q.scores.map((s) => (
                  <tr key={s.criterion}>
                    <th scope="row">{humanize(s.criterion)}</th>
                    <td data-label="Score"><span>{s.score}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="small muted">Evaluation scores: not reported.</p>
        )}
        {q.checks.length ? (
          <div className="table-wrap fits">
            <table className="data-table" data-testid="content-quality-checks">
              <caption className="small muted">Checks of the files, by fixed rules</caption>
              <thead>
                <tr>
                  <th scope="col">Check</th>
                  <th scope="col">Required</th>
                  <th scope="col">Result</th>
                  <th scope="col">Detail</th>
                </tr>
              </thead>
              <tbody>
                {q.checks.map((c) => (
                  <tr key={c.key} data-ok={c.ok}>
                    <th scope="row">
                      {checkName(c.key)}
                      {c.group ? <div className="cell-sub">{humanize(c.group)}</div> : null}
                    </th>
                    <td data-label="Required"><span>{c.required ? "required" : "optional"}</span></td>
                    <td data-label="Result">
                      <span className={`badge ${c.ok ? "badge-ok" : c.present ? "badge-warn" : "badge-bad"}`}>{c.ok ? "ok" : c.present ? "failing" : "missing"}</span>
                    </td>
                    <td className="small" data-label="Detail"><span>{c.detail || "—"}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
        {q.findings?.length ? (
          <div data-testid="content-quality-findings">
            <strong className="small">What the design check found</strong>
            <ul className="stack" style={{ listStyle: "none", margin: "0.5rem 0 0", padding: 0, gap: "0.5rem" }}>
              {q.findings.map((f, i) => (
                <li key={i} className="row" style={{ alignItems: "baseline", gap: "0.6rem" }} data-level={f.level} title={f.code ?? undefined}>
                  <span className={`badge ${f.level === "stops" ? "badge-bad" : "badge-neutral"}`}>{f.level === "stops" ? "Must be solved" : "Note"}</span>
                  <span className="small" style={{ flex: 1, minWidth: 0 }}>{f.text}</span>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
        {q.holds.length ? (
          <div data-testid="content-quality-holds">
            <strong className="small">Held or blocked stages</strong>
            <ul className="small" style={{ margin: 0, paddingLeft: "1rem" }}>
              {q.holds.map((h) => (
                <li key={h.stage_index}>
                  {humanize(h.stage_key)}: <StoredReason text={h.reason ?? ""} />
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </div>
    </div>
  );
}

/** The checks of the files by the names people use; a check without one keeps its own words. */
const CHECK_NAME: Record<string, string> = {
  video: "Film", subtitles_srt: "Subtitles (SRT)", subtitles_vtt: "Subtitles (VTT)", metadata_title: "Title", metadata_description: "Description", metadata_tags: "Tags",
  thumbnail: "Cover picture", disclaimer: "Notice", design_quality: "Look of the piece", render_qa: "Finished file", palette_membership: "Colours of the brand",
  palette_consistency: "Same background", alt_text: "Description of the pictures", package_error: "The check itself failed", image_card: "Picture", message_text: "Text",
};
const checkName = (key: string) => CHECK_NAME[key] ?? humanize(key);
const JUDGED: Record<string, string> = { PASS: "Done", HELD: "Stopped", BLOCKED: "Stopped", FAILED: "Failed", SKIPPED: "Left out" };

// ---- versions + comparison ---------------------------------------------------------------------------------------
function VersionsPanel({ mode, d, tenant, onVersion }: { mode: ApiMode; d: ContentItemDetail; tenant: string | null; onVersion: (v: number | null) => void }) {
  const id = useId();
  const [other, setOther] = useState<number | null>(null);
  const candidates = d.versions.filter((v) => v.version !== d.selected_version);
  const target = other !== null && other !== d.selected_version ? other : null;
  const loadOther = useCallback(() => (target ? contentApi.get(d.content_id, tenant, target) : Promise.resolve(null)), [d.content_id, tenant, target]);
  const cmp = useSandbox<ContentItemDetail | null>(mode, loadOther);
  return (
    <div className="stack">
      <div className="card" data-testid="content-versions">
        <div className="card-head">
          <h2>Versions</h2>
          <span className="small muted">A retry or a regeneration is a new version of the same item.</span>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">Version</th>
                <th scope="col">Status</th>
                <th scope="col">Created</th>
                <th scope="col">Approval</th>
                <th scope="col">Assets</th>
                <th scope="col">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {d.versions.map((v) => (
                <tr key={v.version} data-testid="content-version-row" data-version={v.version} aria-current={v.version === d.selected_version ? "true" : undefined}>
                  <td>
                    <div className="cell-title">v{v.version}</div>
                    <div className="cell-sub">
                      {humanize(v.origin)}
                      {v.requested_by ? ` · by ${v.requested_by}` : ""}
                    </div>
                  </td>
                  <td style={{ maxWidth: 280 }}>
                    <LifecycleBadge status={v.status} label={v.status_label} />
                    <div className="cell-sub">{v.reason_text ?? v.status_reason}</div>
                  </td>
                  <td className="nowrap" title={formatUtc(v.created_at)}>
                    {relativeTime(v.created_at)}
                  </td>
                  <td>{v.approval_decision ?? "no request"}</td>
                  <td>
                    {v.asset_count}
                    <div className="cell-sub">{v.package_complete === null ? "package not reported" : v.package_complete ? "package complete" : "package incomplete"}</div>
                  </td>
                  <td>
                    {v.version !== d.selected_version ? (
                      <button type="button" className="btn btn-sm" onClick={() => onVersion(v.version === d.versions_count ? null : v.version)} data-testid="content-version-view">
                        View
                      </button>
                    ) : (
                      <span className="small muted">shown</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      {candidates.length ? (
        <div className="card" data-testid="content-compare">
          <div className="card-head">
            <h2>Compare versions</h2>
            <div className="field" style={{ margin: 0 }}>
              <label htmlFor={id} className="sr-only">
                Compare with
              </label>
              <select id={id} className="select" value={other ?? ""} onChange={(e) => setOther(e.target.value ? Number(e.target.value) : null)} data-testid="content-compare-select">
                <option value="">Compare v{d.selected_version} with…</option>
                {candidates.map((v) => (
                  <option key={v.version} value={v.version}>
                    v{v.version} ({v.status_label})
                  </option>
                ))}
              </select>
            </div>
          </div>
          {target ? (
            <SectionGate state={cmp.state} retry={cmp.retry} what={`Version ${target}`} testId="content-compare-state" rows={1}>
              {(o) => (o ? <Comparison a={d} b={o} tenant={tenant} /> : null)}
            </SectionGate>
          ) : (
            <p className="small muted" style={{ padding: "0 1.25rem 1rem" }}>
              Choose a version to see its script, media and status next to version {d.selected_version}.
            </p>
          )}
        </div>
      ) : null}
    </div>
  );
}

/** Files both versions have come first; a file only one of them has can still be opened. */
function comparable(a: readonly ContentAsset[], b: readonly ContentAsset[]): { key: string; label: string; both: boolean }[] {
  const key = (x: ContentAsset) => x.role ?? x.kind;
  const seen = new Map<string, { key: string; label: string; both: boolean }>();
  for (const x of [...a, ...b]) if (!seen.has(key(x))) seen.set(key(x), { key: key(x), label: assetLabel(x), both: a.some((y) => key(y) === key(x)) && b.some((y) => key(y) === key(x)) });
  return [...seen.values()].sort((x, y) => Number(y.both) - Number(x.both));
}

function Comparison({ a, b, tenant }: { a: ContentItemDetail; b: ContentItemDetail; tenant: string | null }) {
  const pickId = useId();
  const va = a.versions.find((v) => v.version === a.selected_version);
  const vb = b.versions.find((v) => v.version === b.selected_version);
  const sameScript = !!(va?.payload_sha256 && va.payload_sha256 === vb?.payload_sha256);
  const filesOf = (d: ContentItemDetail) => versionAssets(d.assets, d.selected_version).filter((x) => x.previewable);
  const [fa, fb] = [filesOf(a), filesOf(b)];
  const choices = comparable(fa, fb);
  const first = [fa, fb].flat().find((x) => x.kind === "video") ?? slidesOf(fa)[0] ?? fa.find((x) => x.kind === "image");
  const [role, setRole] = useState<string>(() => (first ? (first.role ?? first.kind) : (choices[0]?.key ?? "")));
  const find = (files: ContentAsset[]) => files.find((x) => (x.role ?? x.kind) === role);
  const same = !!find(fa) && find(fa)?.sha256 === find(fb)?.sha256;
  const side = (d: ContentItemDetail, files: ContentAsset[]) => {
    const media = find(files);
    return (
      <div className="stack" data-testid="content-compare-side" data-version={d.selected_version}>
        <strong>
          v{d.selected_version} · <LifecycleBadge status={d.selected_status} label={d.selected_status_label} />
        </strong>
        <span className="small muted">{d.selected_reason_text ?? d.selected_status_reason}</span>
        {media ? (
          <>
            <FileView key={media.sha256} item={{ ...viewerItem(d, media, tenant, versionAssets(d.assets, d.selected_version)), label: `${assetLabel(media)}, version ${d.selected_version}` }} />
            <span className="small">
              <MediaBadge of={media} /> {media.width && media.height ? `${media.width}×${media.height}` : ""} {media.duration_ms !== null ? durationText(media.duration_ms) : ""}
            </span>
          </>
        ) : (
          <div className="media-thumb">{files.length ? "This version does not have this file" : "No media in this version"}</div>
        )}
        <span className="small muted">
          {files.length} file(s) to view · quality: {d.quality.evaluation_status ?? "not reported"} · approval: {d.approval?.decision ?? "no request"}
        </span>
        <pre className="mono small" style={{ whiteSpace: "pre-wrap", maxHeight: 360, overflow: "auto", margin: 0 }}>
          {d.script?.text || "No script for this version."}
        </pre>
      </div>
    );
  };
  return (
    <div className="card-body stack">
      <Notice tone="info">
        {sameScript ? "The two versions carry the same script (identical)." : "The scripts differ."}
        {same ? " This file is identical in both versions." : ""}
      </Notice>
      {choices.length > 1 ? (
        <div className="field" style={{ margin: 0, maxWidth: 320 }}>
          <label htmlFor={pickId}>File to compare</label>
          <select id={pickId} className="select" value={role} onChange={(e) => setRole(e.target.value)} data-testid="content-compare-file">
            {choices.map((c) => (
              <option key={c.key} value={c.key}>
                {c.label}
                {c.both ? "" : " (one version only)"}
              </option>
            ))}
          </select>
        </div>
      ) : null}
      <div className="compare-files">
        {side(a, fa)}
        {side(b, fb)}
      </div>
    </div>
  );
}

// ---- revision history ---------------------------------------------------------------------------------------------
function HistoryPanel({ d }: { d: ContentItemDetail }) {
  return (
    <div className="card" data-testid="content-history">
      <div className="card-head">
        <h2>Revisions</h2>
        <span className="small muted">Append-only: revision requests and regenerations of this item.</span>
      </div>
      {d.revisions.length === 0 ? (
        <EmptyState title="No revisions yet" testId="content-history-empty">
          A revision request (with the reviewer&apos;s feedback) or a regeneration is recorded here.
        </EmptyState>
      ) : (
        <ul className="list" style={{ listStyle: "none", margin: 0, padding: 0 }}>
          {d.revisions.map((r) => (
            <li key={r.revision_id} className="list-row" style={{ alignItems: "flex-start" }} data-testid="content-revision" data-kind={r.kind}>
              <span className={`badge ${r.kind === "regeneration" ? "badge-accent" : "badge-warn"}`}>{r.kind === "regeneration" ? "Regenerated" : "Revision requested"}</span>
              <div className="grow stack" style={{ gap: "0.25rem" }}>
                <span className="small">
                  From v{r.source_version}
                  {r.new_version ? ` → v${r.new_version}` : ""} · by {r.requested_by}
                  {r.requested_human ? "" : " (workload)"} · {formatUtc(r.created_at)}
                </span>
                {r.feedback ? <blockquote style={{ margin: 0 }}>{r.feedback}</blockquote> : <span className="small muted">No feedback recorded.</span>}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// ---- side cards ---------------------------------------------------------------------------------------------------
/** A decision in words; the record keeps its own. */
const DECIDED: Record<string, string> = { PENDING: "Waits for a decision", GO: "Approved", REJECTED: "Rejected", REVOKED: "Withdrawn", EXPIRED: "Ran out" };

function ApprovalCard({ d, tenant }: { d: ContentItemDetail; tenant: string | null }) {
  const a = d.approval;
  return (
    <section className="card" data-testid="content-approval" aria-labelledby="content-approval-h">
      <div className="card-head">
        <h2 id="content-approval-h">Approval</h2>
        {d.approval_id ? (
          <Link className="btn btn-sm" href={decisionHref(d.approval_id, tenant)} data-testid="content-open-decision">
            Evidence and options
          </Link>
        ) : null}
      </div>
      <div className="card-body">
        {!a ? (
          <p className="small muted" style={{ margin: 0 }}>
            No approval request for this version yet.
          </p>
        ) : (
          <div className="stack">
            <dl className="kv">
              <Kv label="Decision" value={a.decision && (DECIDED[a.decision] ?? humanize(a.decision.toLowerCase()))} testId="content-approval-decision" />
              <Kv label="Requested" value={a.requested_at ? formatUtc(a.requested_at) : null} />
              <Kv label="Expires" value={a.expires_at ? formatUtc(a.expires_at) : null} />
              <Kv label="Approver" value={a.approver_id} />
              <Kv label="Note" value={a.note} />
              <Kv label="Content version" value={a.content_version} />
              <Kv label="Asset hash" value={shortId(a.asset_hash, 16)} mono />
            </dl>
            {a.signoffs.length ? (
              <ul className="small" style={{ margin: 0, paddingLeft: "1rem" }} data-testid="content-signoffs">
                {a.signoffs.map((s, i) => (
                  <li key={`${s.approver_id}-${i}`}>
                    {s.decision} by {s.approver_id} ({s.human ? "human" : "workload"}, {humanize(s.capacity)}) · {formatUtc(s.signed_at)}
                    {s.note ? ` · ${s.note}` : ""}
                  </li>
                ))}
              </ul>
            ) : null}
            <p className="small muted" style={{ margin: 0 }}>
              {a.rule}
            </p>
          </div>
        )}
      </div>
    </section>
  );
}

/** Every attempt to deliver this version, newest first. A simulated delivery never counts as a publication. */
function PublicationHistory({ jobs }: { jobs: ContentItemDetail["publication"]["jobs"] }) {
  const rows = [...jobs].sort((x, y) => (y.updated_at ?? "").localeCompare(x.updated_at ?? ""));
  return (
    <div data-testid="content-publication-history" data-count={rows.length}>
      <strong className="small">Publication history</strong>
      {rows.length ? (
        <ol className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>
          {rows.map((j) => (
            <li key={j.job_id} data-testid="content-publication-job" data-state={j.state} data-synthetic={j.synthetic}>
              {platformLabel(j.platform)}: <strong>{j.progress.label}</strong>. {j.progress.text}
              {j.planned_for ? ` Planned for ${formatUtc(j.planned_for)}.` : ""}
              <span className="muted">
                {" "}
                · {j.updated_at ? formatUtc(j.updated_at) : "time not reported"} · {j.attempts} attempt{j.attempts === 1 ? "" : "s"}
                {j.last_code ? ` · ${humanize(j.last_code)}` : ""}
              </span>
            </li>
          ))}
        </ol>
      ) : (
        <p className="small muted" style={{ margin: 0 }}>
          Nothing was sent to a platform for this version.
        </p>
      )}
    </div>
  );
}

function ScheduleCard({ d, own, onDone }: { d: ContentItemDetail; own: boolean; onDone: () => void }) {
  const s = d.schedule;
  const p = d.publication;
  return (
    <section className="card" data-testid="content-schedule" aria-labelledby="content-schedule-h">
      <div className="card-head">
        <h2 id="content-schedule-h">Schedule & publication</h2>
      </div>
      <div className="card-body stack">
        {s ? (
          <dl className="kv">
            <Kv label="Schedule" value={s.state} testId="content-schedule-state" />
            <Kv label="Scheduled for" value={s.scheduled_at ? formatUtc(s.scheduled_at) : null} />
            <Kv label="Local time" value={`${s.local_time} (${s.timezone})`} />
            <Kv label="Channel" value={s.channel_id} mono />
            <Kv label="Publish state" value={s.publish_state} testId="content-schedule-publish-state" />
            <Kv label="Manual only" value={s.manual_only ? "yes" : "no"} />
            {s.cancel_reason ? <Kv label="Cancelled" value={s.cancel_reason} /> : null}
          </dl>
        ) : (
          <p className="small muted" style={{ margin: 0 }}>
            No schedule prepared for this version.
          </p>
        )}
        <div data-testid="content-publication" data-verified={p.verified.length}>
          {p.verified.length ? (
            <ul className="small" style={{ margin: 0, paddingLeft: "1rem" }}>
              {p.verified.map((v) => (
                <li key={v.job_id}>
                  {v.progress.label} on {platformLabel(v.platform)} ({v.platform_ref}) · {formatUtc(v.published_at)}
                </li>
              ))}
            </ul>
          ) : (
            <Notice tone="info">
              <strong>Not published.</strong> {p.note}
              {p.synthetic_deliveries ? ` ${p.synthetic_deliveries} test delivery record(s) exist; they are never a publication.` : ""}
            </Notice>
          )}
        </div>
        {own ? <PlanWhatsApp d={d} onDone={onDone} /> : null}
        {own ? <PlanYouTube d={d} onDone={onDone} /> : null}
        {own ? <PlanChannel d={d} onDone={onDone} /> : null}
        <PublicationHistory jobs={p.jobs} />
        <div data-testid="content-performance">
          <strong className="small">Performance</strong>
          <p className="small muted" style={{ margin: 0 }}>
            {d.performance.verified_analytics ? "Reported by the platform." : "Not reported: no verified platform analytics exist."} {d.performance.reason ?? ""}
          </p>
          {d.performance.figures.map((f) => (
            <div key={`${f.job_id}-${f.source}`} className="small" data-testid="content-figures">
              {platformLabel(f.platform)}, {f.period_start} to {f.period_end}, {figureAge(f)} {f.synthetic ? <span className="badge badge-warn">practice figures, not real</span> : null}
              <ul style={{ margin: 0, paddingLeft: "1rem" }}>
                {f.metrics.map((m) => (
                  <li key={m.metric}>
                    {YT_METRIC_LABEL[m.metric] ?? humanize(m.metric)}: {metricText(m.metric, m.value)}
                  </li>
                ))}
              </ul>
            </div>
          ))}
          {d.performance.observations.length ? (
            <ul className="small" style={{ margin: 0, paddingLeft: "1rem" }}>
              {d.performance.observations.map((o) => (
                <li key={o.metric}>
                  {humanize(o.metric)}: {o.value ?? "not reported"} {d.performance.synthetic ? "(test data)" : ""}
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      </div>
    </section>
  );
}

function DetailsCard({ d, tenant }: { d: ContentItemDetail; tenant: string | null }) {
  const c = d.costs;
  return (
    <section className="card" data-testid="content-details" aria-labelledby="content-details-h">
      <div className="card-head">
        <h2 id="content-details-h">Details</h2>
        {d.links.execution ? (
          <Link className="btn btn-sm" href={`${d.links.execution}${tenant ? `?tenant=${encodeURIComponent(tenant)}` : ""}`} data-testid="content-link-execution">
            Open the execution
          </Link>
        ) : null}
      </div>
      <div className="card-body stack">
        <dl className="kv">
          <Kv label="Content id" value={d.content_id} mono />
          {d.client_name ? <Kv label="Client" value={`${d.client_name} (${d.tenant_id})`} /> : null}
          <Kv label="Brand" value={d.brand_name ?? d.brand_id} />
          <Kv label="Category" value={d.about.category?.map((c) => c.path).join(" · ")} testId="content-category" />
          <Kv label="Platform" value={d.platform ? humanize(d.platform) : null} />
          <Kv label="Format" value={d.format_label} />
          <Kv label="Topic" value={d.topic} />
          <Kv label="Created" value={d.created_at ? formatUtc(d.created_at) : null} />
          <Kv label="Updated" value={d.updated_at ? formatUtc(d.updated_at) : null} />
          <Kv label="Production run" value={d.production_run_id ? shortId(d.production_run_id, 12) : null} mono />
        </dl>
        <div className="btn-row">
          {d.links.production_run ? (
            <Link className="btn btn-sm" href={d.links.production_run} data-testid="content-link-run">
              Open the production run
            </Link>
          ) : null}
          {d.links.automation ? (
            <Link className="btn btn-sm" href={d.links.automation} data-testid="content-link-automation">
              Automation Studio
            </Link>
          ) : null}
        </div>
        {d.costs_visible && c ? (
          <div data-testid="content-costs">
            <strong className="small">Supplier usage (internal)</strong>
            <dl className="kv">
              <Kv label="Provider requests" value={c.provider_requests} />
              <Kv label="Simulated requests" value={c.mock_requests} />
              <Kv label="Real requests" value={c.real_requests} />
              <Kv label="Real spend" value={c.real_spent_microcredits === null ? null : usdText(c.real_spent_microcredits)} />
              <Kv label="Automation estimate" value={c.automation_estimated_microcredits === null ? null : microcredits(c.automation_estimated_microcredits)} />
              <Kv label="Automation actual" value={c.automation_actual_microcredits === null ? null : microcredits(c.automation_actual_microcredits)} />
              <Kv label="Real spend authorized" value="no" />
            </dl>
            {c.media?.length ? (
              <details data-testid="content-media-costs">
                <summary className="small">Cost of each file ({c.media.length} order{c.media.length > 1 ? "s" : ""})</summary>
                <ProviderOrders orders={c.media} money />
              </details>
            ) : null}
          </div>
        ) : null}
      </div>
    </section>
  );
}

/** Who and what made the item, and the rights of its files. The parts for the client's team are absent for a viewer. */
const GENERATION = { real: "Real provider output", simulated: "Simulated (no real provider made it)", mixed: "Partly real, partly simulated" } as const;
const KIND_LABEL = { real: "real", simulated: "simulated", computed: "computed by rules, no provider" } as const;

function AboutCard({ d }: { d: ContentItemDetail }) {
  const { generation, rights, internal } = d.about;
  return (
    <section className="card" data-testid="content-about" aria-labelledby="content-about-h">
      <div className="card-head">
        <h2 id="content-about-h">How it was made</h2>
      </div>
      <div className="card-body stack">
        <dl className="kv">
          <Kv label="Output" value={generation ? GENERATION[generation] : null} testId="content-generation" />
          <Kv
            label="Rights of the files"
            value={rights ? [...rights.by_status.map((r) => `${humanize(r.status)}: ${r.files}`), ...(rights.not_in_library ? [`not reported: ${rights.not_in_library}`] : [])].join(" · ") : null}
            testId="content-rights"
          />
          {internal ? null : <Kv label="Research" value={d.knowledge_references === null ? null : `${d.knowledge_references} reference(s)`} />}
        </dl>
        {internal ? (
          <>
            <details data-testid="content-research">
              <summary className="small">Research references: {internal.research ? internal.research.length : "not reported"}</summary>
              <ul className="small plain">
                {(internal.research ?? []).map((r, i) => (
                  <li key={i}>
                    {r.title}
                    <span className="muted">
                      {" "}
                      · {r.source ?? "source not reported"} · {humanize(r.usage)} · {r.freshness ? humanize(r.freshness) : "freshness not reported"}
                      {r.synthetic ? " · test data" : ""}
                    </span>
                  </li>
                ))}
              </ul>
            </details>
            <details data-testid="content-agents">
              <summary className="small">Agents: {internal.agents ? internal.agents.length : "not reported"}</summary>
              <ul className="small plain">
                {(internal.agents ?? []).map((g, i) => (
                  <li key={i}>
                    {g.role ?? "Role not reported"} · {g.capability ?? "work not reported"} · {g.status ? humanize(g.status).toLowerCase() : "status not reported"}
                  </li>
                ))}
              </ul>
            </details>
            <details data-testid="content-providers">
              <summary className="small">Stages and providers: {internal.providers ? internal.providers.length : "not reported"}</summary>
              <ul className="small plain">
                {(internal.providers ?? []).map((x) => (
                  <li key={x.stage_index} data-kind={x.kind}>
                    {humanize(withoutCodes(x.stage))}: {KIND_LABEL[x.kind]}
                    {x.kind !== "real" ? "" : ` · ${x.provider_id ?? "provider not reported"} · ${x.model_id ?? "model not reported"}`}
                  </li>
                ))}
              </ul>
            </details>
          </>
        ) : null}
      </div>
    </section>
  );
}

// ---- actions ------------------------------------------------------------------------------------------------------
export function ActionsCard({ d, tenant, onDone, onVersion }: { d: ContentItemDetail; tenant: string | null; onDone: () => void; onVersion: (v: number | null) => void }) {
  const a = useAction();
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const [key, setKey] = useState("");
  const [note, setNote] = useState("");
  const [purpose, setPurpose] = useState("");
  const [forPublication, setForPublication] = useState(false);
  const [confirmed, setConfirmed] = useState<string[]>([]);
  // Mission 45: an approval for publication is about exactly the passport that is shown here.
  const [passport, setPassport] = useState<PassportView | null>(null);
  const choosePublication = () => {
    setForPublication(true);
    setConfirmed([]);
    setPassport(null);
    void a.run(async () => setPassport(await passportApi.passport(d.content_id, tenant)));
  };
  const checks = passport ? openChecks(passport.checks) : null;
  const blocked = forPublication && (!checks || checks.stops.length > 0 || checks.look.some((c) => !confirmed.includes(c.key)));
  const noteId = useId();
  const acts = d.actions;
  const media = statusOf(d);
  const noMedia = media.code || !d.media_status ? `Not possible for this version: ${media.reason ?? "it has no media"}` : null;
  const noPublish = noMedia ?? (acts.why_not_publish ? `${WHY_NOT_DECIDE[acts.why_not_publish] ?? WHY_NOT_DECIDE.ROLE}.` : null);
  const latest = d.selected_version === d.versions_count;
  const open = (k: Dialog) => {
    a.reset();
    setNote("");
    setPurpose("");
    setForPublication(false);
    setKey(intentKey(`content-${k}`));
    setDialog(k);
  };
  const next = useMemo(() => nextVersionApi(d.content_id, tenant, d.production_run_id ?? undefined), [d.content_id, d.production_run_id, tenant]);
  const close = () => setDialog(null);
  const decision = { asset_hash: acts.asset_hash ?? "", content_version: acts.content_version, expected_version: acts.expected_version };
  const finish = (msg: string) => {
    setDialog(null);
    onDone();
    return msg;
  };

  const buttons: { k: Dialog; label: string; state: { allowed: boolean; reason: string | null }; tone: string }[] = [
    { k: "approve", label: "Approve", state: acts.approve, tone: "btn-success" },
    { k: "reject", label: "Reject", state: acts.reject, tone: "btn-danger" },
    { k: "revision", label: "Request revision", state: acts.request_revision, tone: "" },
    { k: "regenerate", label: "Make a new version (simulated, free)", state: acts.regenerate, tone: "" },
    { k: "resume", label: "Resume the run", state: acts.resume, tone: "" },
    { k: "retry", label: "Retry the automation run", state: acts.retry_automation, tone: "" },
  ];
  // Resume is offered only while a run waits on something; retry only for automation items.
  const visible = buttons.filter((b) =>
    b.k === "resume" ? !!acts.resume.run_id && !(acts.resume.reason ?? "").startsWith("Nothing to resume") : b.k === "retry" ? !!acts.retry_automation.run_id : true,
  );
  return (
    <section className="card" data-testid="content-actions" aria-labelledby="content-actions-h">
      <div className="card-head">
        <h2 id="content-actions-h">Actions</h2>
        <span className="small muted">Version {acts.expected_version}</span>
      </div>
      <div className="card-body stack">
        {!latest ? (
          <Notice tone="warn">
            Actions apply to the current version.{" "}
            <button type="button" className="btn btn-sm" onClick={() => onVersion(null)}>
              View it
            </button>
          </Notice>
        ) : null}
        {visible.map((b) => (
          <div key={b.k} data-testid={`content-action-${b.k}`} data-allowed={b.state.allowed}>
            <button type="button" className={`btn ${b.tone}`} style={{ width: "100%" }} disabled={!b.state.allowed || a.busy || !latest} onClick={() => open(b.k)} data-testid={`content-action-${b.k}-button`}>
              {b.label}
            </button>
            {!b.state.allowed ? <RoleNote reason={b.state.reason} testId={`content-action-${b.k}-reason`} /> : null}
          </div>
        ))}
        {!dialog ? <ActionStatus a={a} testId="content-action" /> : null}
        {acts.needs_purpose && latest ? (
          <div data-testid="content-needs-purpose">
            <Notice tone="warn">
              Nearly the same subject is planned already. If this piece is still wanted, make a new version and say what it is for. After that it can also be made for real.
            </Notice>
          </div>
        ) : null}
        {acts.regenerate.allowed && latest && !acts.needs_purpose ? (
          <RealRun
            heading={`Make version ${acts.expected_version + 1} for real`}
            intro="Real AI providers make the new version and charge money for it. First look at what it may cost at most. Looking costs nothing."
            api={next}
            piece={async () => ({ piece: { topic: d.title }, people: null })}
            signature={`${d.content_id}:${acts.expected_version}`}
            disabled={a.busy}
            tenant={tenant}
            onStarted={() => void a.run(async () => (onVersion(null), finish(`Version ${acts.expected_version + 1} was started. Its progress is shown at the top of this page; it needs its own approval.`)))}
          />
        ) : null}
        <PieceKeeping d={d} tenant={tenant} latest={latest} onDone={onDone} />
      </div>
      {dialog === "approve" ? (
        <ConfirmDialog
          title={`Approve version ${acts.expected_version}`}
          confirmLabel="Approve"
          confirmTone="success"
          busy={a.busy}
          confirmDisabled={blocked}
          onCancel={close}
          testId="content-approve-dialog"
          onConfirm={() =>
            void a.run(async () => {
              const about = forPublication && passport ? { passport_sha256: passport.passport_sha256, confirmed_checks: confirmed } : {};
              const r = await contentApi.approve(d.content_id, tenant, { ...decision, note: note.trim() || null, for_publication: forPublication, ...about }, key);
              if (r.approval_decision === "PENDING") return finish(`Your signature is recorded; the approval is not complete yet. ${forPublication ? "Another person still has to sign for the publication. The approvals page names who is missing." : "Another independent person has to sign as well."}`);
              return finish(`${forPublication ? "Approved for publication" : "Approved in the rehearsal"} (${r.approval_decision ?? r.outcome}). ${r.item.next_step ?? r.item.required_action ?? ""}`.trim());
            })
          }
        >
          <p className="small">
            You approve exactly the reviewed bytes (asset hash <code>{shortId(acts.asset_hash, 12)}</code>, content version {acts.content_version ?? "not reported"}). The system refuses
            self-approval and a changed item. Approval never publishes anything.
          </p>
          <fieldset className="stack" style={{ border: 0, padding: 0, margin: 0, gap: "0.35rem" }} data-testid="content-approve-kind">
            <legend className="small">What does this approval mean?</legend>
            <label className="row small" style={{ gap: "0.4rem" }}>
              <input type="radio" name="approve-kind" checked={!forPublication} onChange={() => setForPublication(false)} data-testid="content-approve-rehearsal" /> Approve in the rehearsal: the workflow goes on, nothing may be published
            </label>
            <label className="row small" style={{ gap: "0.4rem" }}>
              <input type="radio" name="approve-kind" checked={forPublication} disabled={!!noPublish} aria-describedby={noPublish ? `${noteId}-publish` : undefined} onChange={choosePublication} data-testid="content-approve-publication" /> Approve for publication: exactly these words and files
            </label>
            {noPublish ? (
              <span id={`${noteId}-publish`} className="small muted" data-testid="content-approve-publication-why">
                {noPublish}
              </span>
            ) : null}
          </fieldset>
          {forPublication && passport ? <ApprovalChecks checks={passport.checks} confirmed={confirmed} onChange={setConfirmed} /> : null}
          <div className="field">
            <label htmlFor={noteId}>Note (optional, recorded with the decision)</label>
            <textarea id={noteId} className="textarea" maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} data-testid="content-approve-note" />
          </div>
          {a.error ? <ActionStatus a={{ done: null, error: a.error }} testId="content-approve" /> : null}
        </ConfirmDialog>
      ) : null}
      {dialog === "reject" ? (
        <ReasonDialog
          title={`Reject version ${acts.expected_version}`}
          confirmLabel="Reject"
          tone="danger"
          busy={a.busy}
          reasonLabel="Reason (recorded with the decision)"
          onCancel={close}
          testId="content-reject-dialog"
          onConfirm={(reason) =>
            void a.run(async () => {
              const r = await contentApi.reject(d.content_id, tenant, { ...decision, note: reason }, key);
              return finish(`Rejected (${r.approval_decision ?? r.outcome}). The item now needs a new version.`);
            })
          }
        >
          {a.error ? <ActionStatus a={{ done: null, error: a.error }} testId="content-reject" /> : null}
        </ReasonDialog>
      ) : null}
      {dialog === "revision" ? (
        <ReasonDialog
          title={`Request a revision of version ${acts.expected_version}`}
          confirmLabel="Request revision"
          busy={a.busy}
          reasonLabel="Feedback for the next version (recorded and shown to the team)"
          onCancel={close}
          testId="content-revision-dialog"
          onConfirm={(feedback) =>
            void a.run(async () => {
              await contentApi.requestRevision(d.content_id, tenant, { ...decision, feedback }, key);
              return finish("Revision requested: this version is rejected with your feedback. A writer regenerates it as a new version.");
            })
          }
        >
          <p className="small">This rejects the current version through the approval path and records your feedback on the item.</p>
          {a.error ? <ActionStatus a={{ done: null, error: a.error }} testId="content-revision" /> : null}
        </ReasonDialog>
      ) : null}
      {dialog === "regenerate" ? (
        <ConfirmDialog
          title={`Regenerate as version ${acts.expected_version + 1}`}
          confirmLabel="Start the new version"
          busy={a.busy}
          confirmDisabled={acts.needs_purpose && purpose.trim().length < 3}
          onCancel={close}
          testId="content-regenerate-dialog"
          onConfirm={() =>
            void a.run(async () => {
              const r = await contentApi.regenerate(d.content_id, tenant, { expected_version: acts.expected_version, feedback: note.trim() || null, ...(acts.needs_purpose ? { other_purpose: purpose.trim() } : {}) }, key);
              onVersion(null);
              return finish(`Version ${r.new_version ?? "?"} started. Its progress is shown at the top of this page; it needs its own approval.`);
            })
          }
        >
          <p className="small">
            A simulated version with the same brand, format, topic and choices starts. No real provider is asked and it costs nothing. The planned time of the version before is
            free again. The new version needs its own independent approval.
          </p>
          {acts.needs_purpose ? (
            <div className="field">
              <label htmlFor={`${noteId}-p`}>What is this piece for, beside the planned one?</label>
              <input id={`${noteId}-p`} className="input" maxLength={300} value={purpose} onChange={(e) => setPurpose(e.target.value)} data-testid="content-regenerate-purpose" />
            </div>
          ) : null}
          <div className="field">
            <label htmlFor={noteId}>Note (optional)</label>
            <textarea id={noteId} className="textarea" maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} data-testid="content-regenerate-note" />
          </div>
          {a.error ? <ActionStatus a={{ done: null, error: a.error }} testId="content-regenerate" /> : null}
        </ConfirmDialog>
      ) : null}
      {dialog === "resume" && acts.resume.run_id ? (
        <ConfirmDialog
          title="Resume the production run"
          confirmLabel="Resume"
          busy={a.busy}
          onCancel={close}
          testId="content-resume-dialog"
          onConfirm={() =>
            void a.run(async () => {
              const r = await productionApi.advance(acts.resume.run_id as string, key);
              return finish(`Run resumed: ${humanize(r.run_status)}.`);
            })
          }
        >
          <p className="small">The run continues from the stage it waits on (for example scheduling preparation after the approval). Nothing is published: live publishing is OFF.</p>
          {a.error ? <ActionStatus a={{ done: null, error: a.error }} testId="content-resume" /> : null}
        </ConfirmDialog>
      ) : null}
      {dialog === "retry" && acts.retry_automation.run_id ? (
        <ConfirmDialog
          title="Retry the automation run"
          confirmLabel="Retry"
          busy={a.busy}
          onCancel={close}
          testId="content-retry-dialog"
          onConfirm={() =>
            void a.run(async () => {
              await automationsApi.retryRun(tenant, acts.retry_automation.run_id as string);
              return finish("Retry queued: it becomes the next version of this item.");
            })
          }
        >
          <p className="small">
            The automation run is retried through its own retry path (attempt {d.retry.attempt ?? "?"} of {d.retry.max_attempts ?? "?"}). Budgets and the client&apos;s lifecycle are checked again.
          </p>
          {a.error ? <ActionStatus a={{ done: null, error: a.error }} testId="content-retry" /> : null}
        </ConfirmDialog>
      ) : null}
    </section>
  );
}
