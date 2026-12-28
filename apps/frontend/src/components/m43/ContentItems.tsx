"use client";

/** Mission 43: content items as a list or as a grid, with a quick view in place. Used by the Content Command Center, the
 * operations page and the client dashboard. */
import Link from "next/link";
import type { ContentItemSummary } from "../../contracts/generated";
import { LifecycleBadge } from "../m44/LifecycleBadge";
import { contentHref, contentMediaUrl } from "../../lib/content-client";
import { formatUtc, platformLabel, relativeTime, shortId } from "../../lib/format";
import { MediaBadge } from "../m44/MediaBadge";
import { ProgressBadge } from "../m44/ProgressBadge";
import { Icon } from "../ui/Icon";
import "../m45/content-board.css";

export type ItemsView = "list" | "grid";

export function ViewSwitch({ view, onChange }: { view: ItemsView; onChange: (v: ItemsView) => void }) {
  return (
    <span className="tabs" role="group" aria-label="View">
      {(["list", "grid"] as const).map((v) => (
        <button key={v} type="button" className="tab" aria-pressed={view === v} onClick={() => onChange(v)} data-testid={`view-${v}`}>
          {v === "list" ? "List" : "Grid"}
        </button>
      ))}
    </span>
  );
}

export function Thumb({ it, tenant }: { it: ContentItemSummary; tenant: string | null }) {
  const url = it.thumbnail_sha256 ? contentMediaUrl(it.content_id, it.thumbnail_sha256, "preview", tenant) : null;
  return (
    <>
      {/* eslint-disable-next-line @next/next/no-img-element -- same-origin BFF preview, authorized per item */}
      {url ? <img src={url} alt="" loading="lazy" /> : <Icon name="file" size={16} />}
      {it.media_kind === "video" || it.media_kind === "audio" ? <span className="play-mark" aria-hidden="true" data-testid="play-mark"><Icon name="play" size={13} /></span> : null}
    </>
  );
}

function Status({ it }: { it: ContentItemSummary }) {
  return (
    <>
      <LifecycleBadge status={it.status} label={it.status_label} testId="content-row-status" />
      <ProgressBadge p={it.publication_progress} />
      {it.stalled ? (
        <span className="badge badge-warn" style={{ marginLeft: 4 }}>
          stalled
        </span>
      ) : null}
    </>
  );
}

const brandOf = (it: ContentItemSummary) => it.brand_name ?? it.brand_id ?? "brand not reported";

export function ContentItems({ items, admin, view, onQuick }: { items: readonly ContentItemSummary[]; admin: boolean; view: ItemsView; onQuick: (it: ContentItemSummary) => void }) {
  if (view === "grid") {
    return (
      <ul className="media-grid" style={{ listStyle: "none", margin: 0 }} data-testid="content-grid">
        {items.map((it) => {
          const t = admin ? it.tenant_id : null;
          return (
            <li key={it.content_id} className="media-tile" data-testid="content-row" data-content-id={it.content_id} data-status={it.status}>
              <button type="button" className="media-thumb with-badge" onClick={() => onQuick(it)} data-testid="content-quick">
                <span className="sr-only">Quick view of {it.title}. </span>
                <Thumb it={it} tenant={t} />
                <MediaBadge of={it} corner />
              </button>
              <div className="media-meta">
                <Link href={contentHref(it.content_id, t)} className="cell-title" data-testid="content-row-link">
                  {it.title}
                </Link>
                <span>
                  <Status it={it} />
                </span>
                <span className="muted">
                  {admin ? `${it.client_name ?? it.tenant_id} · ` : ""}
                  {brandOf(it)}
                </span>
                <span className="muted" title={formatUtc(it.updated_at)}>
                  {it.format_label ?? "format not reported"} · v{it.version} · {relativeTime(it.updated_at)}
                </span>
                <MediaBadge of={it} second />
              </div>
            </li>
          );
        })}
      </ul>
    );
  }
  return (
    <div className="table-wrap content-list">
      <table className="data-table" data-testid="content-table">
        <thead>
          <tr>
            <th scope="col">Content</th>
            {admin ? <th scope="col">Client</th> : null}
            <th scope="col">Brand · destination</th>
            <th scope="col">Status</th>
            <th scope="col">Version</th>
            <th scope="col">Updated</th>
          </tr>
        </thead>
        <tbody>
          {items.map((it) => {
            const t = admin ? it.tenant_id : null;
            return (
              <tr key={it.content_id} data-testid="content-row" data-content-id={it.content_id} data-status={it.status}>
                <th scope="row">
                  <div className="row" style={{ gap: "0.6rem", alignItems: "flex-start", flexWrap: "nowrap" }}>
                    <button type="button" className="media-thumb thumb-button" onClick={() => onQuick(it)} aria-label={`Quick view of ${it.title}`} data-testid="content-quick">
                      <Thumb it={it} tenant={t} />
                    </button>
                    <div>
                      <Link href={contentHref(it.content_id, t)} className="cell-title" data-testid="content-row-link">
                        {it.title}
                      </Link>
                      <div className="cell-sub">
                        {it.format_label ?? "format not reported"}
                        {it.automation ? ` · automation ${it.automation.name ?? shortId(it.automation.automation_id)}` : " · started manually"}
                        {" "}
                        <MediaBadge of={it} />
                      </div>
                    </div>
                  </div>
                </th>
                {admin ? (
                  <td data-label="Client"><div>
                    <div className="cell-title">{it.client_name ?? it.tenant_id}</div>
                    <div className="cell-sub mono">{it.tenant_id}</div>
                </div></td>
                ) : null}
                <td data-label="Brand"><div>
                  <div className="cell-title">{it.brand_name ?? it.brand_id ?? "not reported"}</div>
                  <div className="cell-sub">{it.destination ? `${it.destination.label ?? it.destination.id} (${it.destination.platform ? platformLabel(it.destination.platform) : "platform not reported"})` : "destination not reported"}</div>
                </div></td>
                <td data-label="Status" style={{ maxWidth: 340 }}><div>
                  <Status it={it} />
                  <div className="cell-sub">{it.reason_text ?? it.status_reason}</div>
                  {it.required_action ? (
                    <div className="cell-sub" data-testid="content-row-action">
                      <Icon name="arrow" size={12} /> {it.next_step ?? it.required_action}
                    </div>
                  ) : null}
                </div></td>
                <td className="nowrap" data-label="Version" data-wide><div>
                  v{it.version}
                  {it.versions_count > 1 ? <div className="cell-sub">{it.versions_count} versions</div> : null}
                </div></td>
                <td className="nowrap" data-label="Updated" title={formatUtc(it.updated_at)}>
                  {relativeTime(it.updated_at)}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
