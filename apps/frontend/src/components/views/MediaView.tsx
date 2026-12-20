"use client";

/**
 * /media: media library and previews.
 *
 * The base contract has GET /sandbox/v1/media/{asset_id} (metadata) and /media/{asset_id}/content (bytes) but no list
 * endpoint. The library section therefore probes GET /sandbox/v1/media and, when the backend answers with a
 * route-level 404/405, shows an honest "not available in this build" state (no sample assets are invented). A
 * single asset can be looked up by id; an image preview is shown only for a raster image mime the backend reported.
 * There is no upload, delete, publish or rights control here.
 */
import { useCallback, useId, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import type { MediaMetadata } from "../../contracts/generated";
import { optionalGet, type Optional } from "../../lib/optional";
import { sandboxGet } from "../../lib/sandbox-client";
import { useConsoleResource } from "../../lib/use-workflow";
import { formatInt } from "../../lib/format";
import { errText } from "../forms/shared";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, Notice, PageHeader } from "../ui/primitives";
import { ApiUnavailable, ResourceGate } from "../ui/resource";

/** What a list endpoint would return. Not in the base contract: requested from the media lane. */
export interface MediaListWanted {
  items: MediaMetadata[];
  next_cursor?: string | null;
  synthetic?: true;
}

export const MEDIA_LIST_CONTRACT = "GET /sandbox/v1/media?brand_id=&limit=&cursor= → {items: MediaMetadata[], next_cursor, synthetic}";
const OFFLINE_LIST: Optional<MediaListWanted> = {
  available: false,
  reason: "Offline Demo Mode bundles no media sample, and the base contract has no media list endpoint",
};
const ASSET_ID = /^[A-Za-z0-9_.-]{1,128}$/;
const PREVIEW_MIME = new Set(["image/png", "image/jpeg", "image/gif", "image/webp"]);

function Header() {
  return (
    <PageHeader
      eyebrow="Workspace · Media"
      title="Media Library"
      subtitle="Generated and supplied media assets for the brand in scope, with metadata and previews. Read-only: nothing is uploaded, published or licensed from this page."
    />
  );
}

function Metadata({ m }: { m: MediaMetadata }) {
  const previewable = PREVIEW_MIME.has(m.mime.toLowerCase());
  return (
    <section className="card" data-testid="media-asset" data-asset-id={m.asset_id} data-mime={m.mime}>
      <div className="card-head">
        <div>
          <h2>
            Asset <code>{m.asset_id}</code> {m.synthetic === true ? <SyntheticLabel /> : null}
          </h2>
          <p>Metadata exactly as returned by GET /sandbox/v1/media/{"{asset_id}"}.</p>
        </div>
      </div>
      <div className="card-body stack">
        <dl className="kv">
          <dt>Brand</dt>
          <dd>{m.brand_id}</dd>
          <dt>Property</dt>
          <dd>{m.property_id ?? "None"}</dd>
          <dt>MIME type</dt>
          <dd>{m.mime}</dd>
          <dt>Size</dt>
          <dd>{formatInt(m.bytes)} bytes</dd>
          <dt>SHA-256</dt>
          <dd>
            <code>{m.sha256}</code>
          </dd>
        </dl>
        {previewable ? (
          <figure data-testid="media-preview" style={{ margin: 0 }}>
            {/* eslint-disable-next-line @next/next/no-img-element -- bytes come from the same-origin BFF, not a static asset */}
            <img src={`/api/sandbox/media/${encodeURIComponent(m.asset_id)}/content`} alt={`Preview of asset ${m.asset_id}`} style={{ maxWidth: "100%", maxHeight: 360, borderRadius: 8 }} />
            <figcaption className="muted small">Synthetic sandbox media; not evidence and not cleared for publication.</figcaption>
          </figure>
        ) : (
          <p className="muted" data-testid="media-no-preview">
            No inline preview for {m.mime}: only PNG, JPEG, GIF and WebP images are previewed.
          </p>
        )}
      </div>
    </section>
  );
}

function Lookup({ offline }: { offline: boolean }) {
  const id = useId();
  const [assetId, setAssetId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [meta, setMeta] = useState<MediaMetadata | null>(null);
  const valid = ASSET_ID.test(assetId.trim());
  async function lookup() {
    setBusy(true);
    setError(null);
    setMeta(null);
    try {
      setMeta(await sandboxGet<MediaMetadata>(`media/${encodeURIComponent(assetId.trim())}`));
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="card" data-testid="media-lookup">
      <div className="card-head">
        <div>
          <h2>
            Look up an asset <SyntheticLabel />
          </h2>
          <p>Reads one asset&apos;s metadata under the authenticated tenant and brand scope (another brand&apos;s asset is refused by the backend).</p>
        </div>
      </div>
      <div className="card-body stack">
        {offline && <Notice tone="warn">Offline Demo Mode: lookup is disabled (no backend, no bundled media).</Notice>}
        <div className="form-grid">
          <div className="field span-2">
            <label htmlFor={`${id}-asset`}>Asset ID</label>
            <input id={`${id}-asset`} className="input" maxLength={128} value={assetId} disabled={offline || busy} onChange={(e) => setAssetId(e.target.value)} data-testid="media-asset-id" />
          </div>
        </div>
        <div className="btn-row">
          <button type="button" className="btn btn-primary" onClick={lookup} disabled={offline || busy || !valid} data-testid="media-lookup-submit">
            <Icon name="search" size={14} /> {busy ? "Looking up…" : "Look up"}
          </button>
        </div>
        {error && <Notice tone="bad">{error}</Notice>}
        {meta && <Metadata m={meta} />}
      </div>
    </section>
  );
}

export function MediaView({ mode }: { mode: ApiMode }) {
  const offline = mode === "offline-demo";
  const loadList = useCallback(() => optionalGet<MediaListWanted>("media?limit=50", "media list"), []);
  // Offline: the honest unavailable state itself is the "sample" (no media is invented).
  const list = useConsoleResource<Optional<MediaListWanted>>(mode, loadList, OFFLINE_LIST);
  return (
    <ResourceGate resources={[list]} header={<Header />} loadingLabel="Loading the media library…" rows={1}>
      {() => {
        const l = list.state.data as Optional<MediaListWanted>;
        return (
          <>
            <Header />
            <div className="stack" data-testid="media">
              <section className="card" data-testid="media-library" data-available={String(l.available)}>
                <div className="card-head">
                  <div>
                    <h2>Library</h2>
                    <p>Assets for the brand in scope, newest first.</p>
                  </div>
                </div>
                <div className="card-body stack">
                  {!l.available ? (
                    <ApiUnavailable what="The media list API" reason={l.reason} contract={MEDIA_LIST_CONTRACT} testId="media-unavailable" />
                  ) : l.data.items.length === 0 ? (
                    <EmptyState icon="box" title="No media assets yet" testId="media-empty">
                      Generated media appears here once a workflow stores an asset.
                    </EmptyState>
                  ) : (
                    l.data.items.map((m) => <Metadata key={m.asset_id} m={m} />)
                  )}
                </div>
              </section>
              <Lookup offline={offline} />
            </div>
          </>
        );
      }}
    </ResourceGate>
  );
}
