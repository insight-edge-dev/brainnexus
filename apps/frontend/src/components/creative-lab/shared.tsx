"use client";

/**
 * Mission 41 Lane C (operator-approved beyond RC4): shared pieces of the creative production lab views
 * (/creative/briefs, /creative/qc, /creative/dna). Previews load through the same-origin BFF preview route of a
 * registered, brand-authorized asset only; a file type the console does not render inline is offered as a download.
 */
import type { ReactNode } from "react";
import type { BrandList } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { assetDownloadUrl, assetPreviewUrl } from "../../lib/creative-client";
import { LANE_C_LABEL, toneBadge, verdictView, type OutputAsset } from "../../lib/creative-lab-client";
import { NOT_REPORTED } from "../../lib/reported";
import { sandboxApi } from "../../lib/sandbox-client";
import { useSandbox } from "../../lib/use-sandbox";
import { shortId } from "../../lib/format";
import { MediaBadge } from "../m44/MediaBadge";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon, type IconName } from "../ui/Icon";
import { PageHeader } from "../ui/primitives";

export const LAB_TABS: { href: string; label: string; icon: IconName }[] = [
  { href: "/creative/briefs", label: "Creative briefs", icon: "file" },
  { href: "/creative/qc", label: "QC & output", icon: "check" },
  { href: "/creative/references", label: "References", icon: "file" },
  { href: "/creative/ratings", label: "Rate pieces", icon: "check" },
  { href: "/creative/dna", label: "Creative DNA", icon: "layers" },
];

export function LabHeader({ title, subtitle, current, onRefresh }: { title: string; subtitle: ReactNode; current: string; onRefresh?: () => void }) {
  return (
    <>
      <PageHeader
        eyebrow={LANE_C_LABEL}
        title={
          <>
            {title} {current === "/creative/qc" ? null /* holds real and simulated pieces: each one carries its own label */ : <SyntheticLabel />}
          </>
        }
        subtitle={subtitle}
        actions={
          onRefresh ? (
            <button type="button" className="btn btn-sm" onClick={onRefresh}>
              <Icon name="refresh" size={14} /> Refresh
            </button>
          ) : undefined
        }
      />
      <nav className="tabs" aria-label="Creative production lab" style={{ marginBottom: "1rem" }}>
        {LAB_TABS.map((t) => (
          <a key={t.href} className="tab" href={t.href} aria-current={t.href === current ? "page" : undefined}>
            <Icon name={t.icon} size={14} /> {t.label}
          </a>
        ))}
      </nav>
    </>
  );
}

/** Offline Demo Mode: the lab is server-side state (stored briefs, renders, QC reports, DNA profiles); no sample output
 * stands in for a render, because a bundled picture would read as something this console produced. */
export function OfflineLab({ what }: { what: string }) {
  return (
    <div className="notice warn" data-testid="creative-lab-offline" data-state="OFFLINE">
      <Icon name="info" size={16} />
      <div>
        <strong>{what} is not available in Offline Demo Mode.</strong> Briefs, renders, QC reports and Creative DNA profiles are stored by the system; no sample
        output is shown in their place. Open the connected application to use the creative tools.
      </div>
    </div>
  );
}

export function LaneNotice() {
  return (
    <div className="notice info" data-testid="creative-lab-scope">
      <Icon name="shield" size={16} />
      <div>
        Outputs are labelled <strong>TEST DATA</strong> unless they were made from recorded provider media. Nothing is published (publish BLOCKED),
        approved (approval effect NONE) or accepted: a QC pass reads &quot;pending human review&quot; and human acceptance is a separate, independent step.
      </div>
    </div>
  );
}

export function useBrands(mode: ApiMode) {
  return useSandbox<BrandList>(mode, sandboxApi.brands);
}

export function VerdictBadge({ verdict, testId }: { verdict: string | null | undefined; testId?: string }) {
  const v = verdictView(verdict);
  return (
    <span className={`badge ${toneBadge(v.tone)}`} title={v.detail} data-testid={testId} data-verdict={verdict ?? "NOT_REPORTED"}>
      {v.label}
    </span>
  );
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt>{label}</dt>
      <dd>{children ?? NOT_REPORTED}</dd>
    </>
  );
}

/** A plain list of strings; an absent list reads "not reported", an empty one "none". */
export function TextList({ items, empty = "none" }: { items: readonly string[] | null | undefined; empty?: string }) {
  if (!items) return <span className="muted">{NOT_REPORTED}</span>;
  if (items.length === 0) return <span className="muted">{empty}</span>;
  return (
    <ul style={{ margin: 0, paddingLeft: "1.1rem", display: "grid", gap: "0.2rem" }}>
      {items.map((t, i) => (
        <li key={`${i}-${t.slice(0, 24)}`}>{t}</li>
      ))}
    </ul>
  );
}

/**
 * One stored output. Image, video and audio types render inline through the preview route; any other type is a
 * download link. `<video>` / `<audio>` carry controls and never autoplay.
 */
export function AssetMedia({ brand, asset, posterSha, maxHeight = 360, caption }: { brand: string; asset: OutputAsset; posterSha?: string | null; maxHeight?: number; caption?: ReactNode }) {
  const src = assetPreviewUrl(brand, asset.sha);
  const poster = posterSha ? assetPreviewUrl(brand, posterSha) : null;
  const dl = assetDownloadUrl(brand, asset.sha);
  const label = `${asset.role}${asset.aspect ? ` ${asset.aspect}` : ""}${asset.unitId ? ` · ${asset.unitId}` : ""}`;
  const what = (n: string) => (asset.synthetic ? `(TEST DATA ${n})` : `(includes AI-generated media)`);
  let media: ReactNode;
  if (!src) media = <span className="muted small">no preview (invalid asset hash)</span>;
  else if (asset.kind === "image")
    // eslint-disable-next-line @next/next/no-img-element -- authorized same-origin preview bytes, not a static asset
    media = <img src={src} alt={`${label} ${what("render")}`} style={{ maxWidth: "100%", maxHeight, objectFit: "contain", display: "block", borderRadius: 6 }} />;
  else if (asset.kind === "video")
    media = <video controls preload="metadata" src={src} poster={poster ?? undefined} style={{ maxWidth: "100%", maxHeight, display: "block", borderRadius: 6 }} aria-label={`${label} ${what("render")}`} />;
  else if (asset.kind === "audio") media = <audio controls preload="none" src={src} aria-label={`${label} ${what("audio")}`} style={{ width: "100%" }} />;
  else
    media = dl ? (
      <a className="btn btn-sm" href={dl} download>
        <Icon name="file" size={14} /> Download {asset.role}
      </a>
    ) : (
      <span className="muted small">not downloadable</span>
    );
  return (
    <figure className="media-tile" style={{ margin: 0 }} data-testid="creative-asset" data-role={asset.role} data-kind={asset.kind}>
      <div className="with-badge" style={{ background: "var(--bg)", display: "flex", alignItems: "center", justifyContent: "center", padding: "0.5rem", minHeight: 80 }}><MediaBadge of={asset} corner />{media}</div>
      <figcaption className="media-meta">
        <span>
          <strong>{label}</strong> <MediaBadge of={asset} />
          {asset.reused ? <span className="badge badge-neutral" style={{ marginLeft: 4 }}>reused</span> : null}
        </span>
        <span className="muted">
          {asset.mime ?? `type ${NOT_REPORTED}`}
          {asset.width && asset.height ? ` · ${asset.width}×${asset.height}` : ""}
          {asset.durationMs ? ` · ${(asset.durationMs / 1000).toFixed(1)} s` : ""}
        </span>
        <code className="muted" title={asset.sha}>
          {shortId(asset.sha, 12)}
        </code>
        {caption}
      </figcaption>
    </figure>
  );
}

/** A plain asset reference made from a hash the production reports (role/type from the production's asset list). */
export function assetFor(assets: readonly OutputAsset[], sha: string | null | undefined, role: string): OutputAsset | null {
  if (!sha) return null;
  return (
    assets.find((a) => a.sha === sha) ?? {
      role,
      sha,
      mime: null,
      kind: "file",
      unitId: null,
      aspect: null,
      width: null,
      height: null,
      durationMs: null,
      reused: false,
      synthetic: true,
    }
  );
}

export function Card({ title, sub, testId, badge, children }: { title: ReactNode; sub?: ReactNode; testId: string; badge?: ReactNode; children: ReactNode }) {
  return (
    <section className="card" data-testid={testId}>
      <div className="card-head">
        <div>
          <h2>{title}</h2>
          {sub ? <p>{sub}</p> : null}
        </div>
        {badge}
      </div>
      <div className="card-body stack">{children}</div>
    </section>
  );
}
