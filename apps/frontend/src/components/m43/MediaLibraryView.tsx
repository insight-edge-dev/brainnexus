"use client";

/**
 * Mission 43 (operator OP-12/OP-13, beyond RC4): the stored media of a client: where each file is, how much is stored,
 * which files are the same content in several brands, versions, retention, legal holds and open or failed uploads.
 *
 * Only finished files and approved reusable assets go to the managed store; working files stay on local storage. A size
 * nobody recorded reads "not reported", never 0. The client's own team changes the library (the backend checks the
 * role of every change); a Super Admin reads it, and each read is recorded.
 */
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useCallback, useId, useState, type FormEvent, type ReactNode } from "react";
import { creativeApi } from "../../lib/creative-client";
import { formatInt, formatUtc, humanize, shortId } from "../../lib/format";
import {
  LIBRARY_ERROR_TEXT,
  bytesText,
  basisText,
  fileName,
  placeText,
  libraryFileUrl,
  mediaLibraryApi,
  roleName,
  tierText,
  type LibraryAsset,
  type LibraryAssetDetail,
  type LibraryDuplicates,
  type LibraryList,
  type LibraryReconcile,
  type LibraryScope,
  type LibraryStoreHealth,
  type LibraryUploads,
  type LibraryUsage,
} from "../../lib/media-library-client";
import type { ApiMode } from "../../lib/mode";
import { intentKey, registerErrorText } from "../../lib/multiclient-client";
import { ORIGIN_OPTIONS, RELEASE_OPTIONS } from "../../lib/media-status";
import { withKind } from "../../lib/property-kind";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ConnectedOnly, Pager, ReasonDialog, ScopeBar, ScopeOnNotFound, useAction, useWorkspaceScope } from "../m37/common";
import { contentHref } from "../../lib/content-client";
import { executionHref } from "../../lib/executions-client";
import { Kv, SectionGate } from "../m41/common";
import { MediaBadge } from "../m44/MediaBadge";
import { ScopeRequired } from "../ScopeRequired";
import { Icon } from "../ui/Icon";
import { EmptyState, KpiCard, LoadingState, PageHeader } from "../ui/primitives";
import { ViewSwitch, type ItemsView } from "./ContentItems";
import { FileView, Lightbox, type ViewerItem } from "./MediaViewer";

registerErrorText(LIBRARY_ERROR_TEXT);
const LIMIT = 24;
type Tab = "files" | "usage" | "duplicates" | "uploads";
const TABS: [Tab, string][] = [
  ["files", "Files"],
  ["usage", "Usage by brand"],
  ["duplicates", "Duplicates"],
  ["uploads", "Uploads and checks"],
];
const STATE_LABEL: Record<LibraryAsset["state"], string> = { ACTIVE: "Active", SOFT_DELETED: "Deleted (can be restored)", EXPIRED: "Expired", PURGE_PENDING: "Waiting for purge", PURGED: "Purged" };
/** Purged is what the record says; a file that is still stored is not called removed. */
const stateText = (a: LibraryAsset): string => (a.state !== "PURGED" || a.file_left === false || a.file_left === undefined ? STATE_LABEL[a.state] : a.file_left ? "Removal not finished: the file is still stored" : "Purged; the storage could not be asked");
const UPLOAD_LABEL: Record<string, string> = { QUEUED: "Queued", STORED: "Stored", FAILED: "Failed", UNCERTAIN: "Outcome not known" };
const UPLOAD_BADGE: Record<string, string> = { QUEUED: "badge-warn", STORED: "badge-ok", FAILED: "badge-bad", UNCERTAIN: "badge-hold" };

interface Rights {
  write: boolean;
  hold: boolean;
  purge: boolean;
}

function Header() {
  return (
    <PageHeader
      eyebrow="Media"
      title="Media library"
      subtitle="Every stored file of a brand: where it is, how much space it uses, its versions, retention and legal holds. Finished files and approved reusable assets go to the managed store; working files stay on local storage."
      actions={
        <Link className="btn" href="/media">
          <Icon name="box" size={15} /> Media tools
        </Link>
      }
    />
  );
}

export function MediaLibraryView({ mode }: { mode: ApiMode }) {
  if (mode !== "connected-sandbox")
    return (
      <>
        <Header />
        <ConnectedOnly what="The media library" />
      </>
    );
  return <Connected mode={mode} />;
}

function Connected({ mode }: { mode: ApiMode }) {
  const scope = useWorkspaceScope(mode);
  const [tab, setTab] = useState<Tab>("files");
  const known = scope.settled && (!!scope.client.state.data || !!scope.client.state.error);
  const reading = scope.admin && !!scope.tenantParam;
  const human = !scope.admin;
  const has = (...r: string[]) => human && r.some((x) => scope.roles?.includes(x));
  const rights: Rights = { write: has("publisher", "brand_editor"), hold: has("tenant_admin", "sandbox_approver"), purge: has("tenant_admin") };
  const at: LibraryScope | null = scope.brandId ? { tenant: scope.tenantParam, brand: scope.brandId } : null;
  const key = `${scope.tenantId}/${scope.brandId}`;
  let body: ReactNode;
  if (scope.ctx.state.error) body = <SectionGate state={scope.ctx.state} retry={scope.ctx.retry} what="Your account" testId="library-account">{() => null}</SectionGate>;
  else if (!known) body = <LoadingState label="Loading organizations and brands…" rows={2} />;
  else if (scope.admin && !reading) body = <ScopeRequired missing="client" />;
  else if (!at)
    body = (
      <EmptyState title="This organization has no brand yet" testId="library-no-brand">
        Media belongs to a brand. Add a brand first.
      </EmptyState>
    );
  else
    body = (
      <>
        <ScopeBar scope={scope} testId="library-scope" />
        {reading ? (
          <div className="notice info" data-testid="library-reading">
            <Icon name="lock" size={16} />
            <div>You are reading a client&apos;s library. Only the client&apos;s own team changes it. Each read is recorded in the audit trail.</div>
          </div>
        ) : null}
        <Summary mode={mode} tenant={at.tenant} />
        <div className="tabs" role="tablist" aria-label="Media library sections">
          {TABS.map(([k, label]) => (
            <button key={k} type="button" role="tab" className="tab" aria-selected={tab === k} data-testid={`library-tab-${k}`} onClick={() => setTab(k)}>
              {label}
            </button>
          ))}
        </div>
        <div role="tabpanel" key={`${key}/${tab}`} data-testid={`library-panel-${tab}`}>
          {tab === "files" ? <Files mode={mode} at={at} rights={rights} /> : null}
          {tab === "usage" ? <Usage mode={mode} tenant={at.tenant} /> : null}
          {tab === "duplicates" ? <Duplicates mode={mode} tenant={at.tenant} /> : null}
          {tab === "uploads" ? <Uploads mode={mode} at={at} rights={rights} /> : null}
        </div>
      </>
    );
  return (
    <div className="stack" data-testid="media-library-page">
      <Header />
      {body}
      <ScopeOnNotFound scope={scope} error={scope.client.state.error} />
    </div>
  );
}

// ---- totals and the store --------------------------------------------------------------------------------------------
const SERVICE: Record<string, string> = { AUTHORIZED: "authorized", REFUSED: "refused", NOT_SELECTED: "not selected" };

function Summary({ mode, tenant }: { mode: ApiMode; tenant: string | null }) {
  const loadUsage = useCallback(() => mediaLibraryApi.usage(tenant), [tenant]);
  const loadStore = useCallback(() => mediaLibraryApi.store(tenant), [tenant]);
  const usage = useSandbox<LibraryUsage>(mode, loadUsage);
  const store = useSandbox<LibraryStoreHealth>(mode, loadStore);
  return (
    <>
      <SectionGate state={usage.state} retry={usage.retry} what="Storage totals" testId="library-usage-state" rows={1}>
        {(u) => (
          <div className="grid grid-kpi" data-testid="library-totals">
            <KpiCard icon="box" label="Files stored" value={formatInt(u.total.files)} note={bytesText(u.total.bytes)} testId="library-total" />
            <KpiCard icon="globe" label="In the managed store" value={formatInt(u.managed.files)} note={bytesText(u.managed.bytes)} testId="library-managed" />
            <KpiCard icon="database" label="On local storage" value={formatInt(u.working.files)} note={bytesText(u.working.bytes)} testId="library-working" />
            <KpiCard icon="alert" label="Uploads to look at" value={formatInt(u.brands.reduce((n, b) => n + b.uploads_open + b.uploads_failed, 0))} note={`${formatInt(u.brands.reduce((n, b) => n + b.uploads_failed, 0))} failed`} testId="library-open-uploads" />
          </div>
        )}
      </SectionGate>
      <SectionGate state={store.state} retry={store.retry} what="Media store" testId="library-store-state" rows={1}>
        {(h) => (
          <p className="small" data-testid="library-store" data-working={h.working_state} data-managed={h.managed_state} style={{ margin: 0 }}>
            Local storage: <strong>{h.working_state === "AVAILABLE" ? "available" : h.working_state === "NOT_CREATED" ? "no file stored yet" : "not available"}</strong>
            {h.free_bytes === null ? "" : ` (${bytesText(h.free_bytes)} free)`}. Managed store:{" "}
            <strong>
              {h.managed_provider ? `${humanize(h.managed_provider)}, ` : ""}
              {SERVICE[h.managed_state]}
            </strong>
            {h.managed_state === "AUTHORIZED" && h.managed_uploads !== "AUTHORIZED" ? "; uploads are refused" : ""}
            {h.codes.length ? (
              <>
                {" "}(<code>{h.codes.join(", ")}</code>)
              </>
            ) : null}
            . This check reads the authorization records; it does not contact the provider.
          </p>
        )}
      </SectionGate>
    </>
  );
}

// ---- files -----------------------------------------------------------------------------------------------------------
function Files({ mode, at, rights }: { mode: ApiMode; at: LibraryScope; rights: Rights }) {
  const ids = { kind: useId(), state: useId(), tier: useId(), sort: useId(), q: useId(), origin: useId(), release: useId() };
  const [f, setF] = useState({ kind: "", state: "", tier: "", sort: "finished", q: "", final: "", held: "", origin: "", release: "", unnamed: "" });
  const [draft, setDraft] = useState("");
  const [offset, setOffset] = useState(0);
  const asked = useSearchParams().get("file");
  const [open, setFile] = useState<string | null>(asked && /^[0-9a-f]{64}$/.test(asked) ? asked : null);
  /** The address follows the open file, so a link to it can be copied. */
  const setOpen = (sha: string | null) => {
    const u = new URL(window.location.href);
    if (sha) u.searchParams.set("file", sha);
    else u.searchParams.delete("file");
    window.history.replaceState(null, "", u);
    setFile(sha);
  };
  const [view, setView] = useState<ItemsView>("list");
  const [large, setLarge] = useState<string | null>(null);
  const { tenant, brand } = at;
  const load = useCallback(() => mediaLibraryApi.list({ tenant, brand }, { ...f, limit: LIMIT, offset }), [tenant, brand, f, offset]);
  const list = useSandbox<LibraryList>(mode, load);
  const set = (p: Partial<typeof f>) => (setOffset(0), setF((c) => ({ ...c, ...p })));
  const filtered = !!(f.kind || f.state || f.tier || f.q || f.final || f.held || f.origin || f.release || f.unnamed);
  const pick = (id: string, label: string, k: "kind" | "state" | "tier" | "sort" | "origin" | "release", opts: readonly [string, string][]) => (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select id={id} className="select" value={f[k]} onChange={(e) => set({ [k]: e.target.value })} data-testid={`library-filter-${k}`}>
        {opts.map(([v, l]) => (
          <option key={v} value={v}>
            {l}
          </option>
        ))}
      </select>
    </div>
  );
  if (open) return <Detail mode={mode} at={at} sha={open} rights={rights} onOpen={setOpen} onBack={() => (setOpen(null), list.refresh())} />;
  return (
    <section className="card" aria-label="Stored files">
      <div className="toolbar" style={{ flexWrap: "wrap" }} data-testid="library-filters">
        {pick(ids.kind, "Type", "kind", [["", "All"], ["image", "Images"], ["video", "Videos"], ["audio", "Audio"], ["document", "Documents"]])}
        {pick(ids.origin, "Origin", "origin", ORIGIN_OPTIONS)}
        {pick(ids.release, "Release", "release", RELEASE_OPTIONS)}
        {pick(ids.tier, "Stored in", "tier", [["", "Anywhere"], ["MANAGED", "Managed store"], ["WORKING", "Local storage"]])}
        {pick(ids.state, "State", "state", [["", "All"], ...(Object.entries(STATE_LABEL) as [string, string][])])}
        {pick(ids.sort, "Order", "sort", [["finished", "Finished files first"], ["newest", "Newest first"], ["largest", "Largest first"], ["expiring", "Expiring first"]])}
        <label className="row small" style={{ alignSelf: "end", gap: "0.35rem" }}>
          <input type="checkbox" checked={f.final === "true"} onChange={(e) => set({ final: e.target.checked ? "true" : "" })} data-testid="library-filter-final" /> Finished files only
        </label>
        <label className="row small" style={{ alignSelf: "end", gap: "0.35rem" }}>
          <input type="checkbox" checked={f.held === "true"} onChange={(e) => set({ held: e.target.checked ? "true" : "" })} data-testid="library-filter-held" /> On legal hold
        </label>
        <label className="row small" style={{ alignSelf: "end", gap: "0.35rem" }}>
          <input type="checkbox" checked={f.unnamed === "true"} onChange={(e) => set({ unnamed: e.target.checked ? "true" : "" })} data-testid="library-filter-unnamed" /> Page or channel not named
        </label>
        <form
          className="field"
          role="search"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            set({ q: draft.trim() });
          }}
        >
          <label htmlFor={ids.q}>Name or hash</label>
          <span className="row" style={{ gap: "0.35rem" }}>
            <input id={ids.q} className="input" maxLength={200} value={draft} onChange={(e) => setDraft(e.target.value)} data-testid="library-filter-q" />
            <button type="submit" className="btn btn-sm">
              <Icon name="search" size={14} /> Search
            </button>
          </span>
        </form>
        <span style={{ alignSelf: "end" }}>
          <ViewSwitch view={view} onChange={setView} />
        </span>
      </div>
      <SectionGate state={list.state} retry={list.retry} what="Stored files" testId="library-files-state">
        {(d) =>
          d.items.length === 0 ? (
            <EmptyState title={filtered ? "No file matches these filters" : "No file stored yet"} testId="library-empty">
              {filtered ? "Change or clear the filters." : "Files appear here when content is produced for this brand or a file is added."}
            </EmptyState>
          ) : (
            <>
              {view === "grid" ? (
                <ul className="media-grid" style={{ listStyle: "none", margin: 0 }} data-testid="library-grid">
                  {d.items.map((a) => (
                    <li key={a.asset_id} className="media-tile" data-testid="library-row" data-sha={a.sha256} data-tier={a.tier} data-state={a.state}>
                      <button type="button" className="media-thumb" onClick={() => (playable(a) ? setLarge(a.sha256) : setOpen(a.sha256))} aria-label={`Open ${fileName(a)}`} data-testid="library-tile">
                        <Thumb a={a} at={at} fill />
                      </button>
                      <div className="media-meta">
                        <button type="button" className="btn btn-ghost btn-sm" style={{ padding: 0, textAlign: "left" }} onClick={() => setOpen(a.sha256)} data-testid="library-open">
                          {fileName(a)}
                        </button>
                        <span className="muted">
                          {humanize(a.kind)} · {bytesText(a.byte_size)} · {stateText(a)} · {placeText(a.made_for)}
                        </span>
                        <span>
                          <MediaBadge of={a} />
                        </span>
                        {a.on_hold ? <span className="badge badge-hold">Legal hold</span> : null}
                      </div>
                    </li>
                  ))}
                </ul>
              ) : (
              <div className="table-wrap">
                <table className="data-table" data-testid="library-table">
                  <caption>Stored files of this brand</caption>
                  <thead>
                    <tr>
                      {["File", "Stored in", "Size", "Rights", "Retention", "State"].map((h) => (
                        <th key={h} scope="col">
                          {h}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {d.items.map((a) => (
                      <tr key={a.asset_id} data-testid="library-row" data-sha={a.sha256} data-tier={a.tier} data-state={a.state}>
                        <th scope="row">
                          <span className="row" style={{ gap: "0.6rem", alignItems: "flex-start", flexWrap: "nowrap" }}>
                            <Thumb a={a} at={at} />
                            <span>
                              <button type="button" className="btn btn-ghost btn-sm" style={{ padding: 0, textAlign: "left" }} onClick={() => setOpen(a.sha256)} data-testid="library-open">
                                {fileName(a)}
                              </button>
                              <span className="cell-sub" style={{ display: "block" }}>
                                {humanize(a.kind)}
                                {a.final_deliverable ? " · finished file" : ""} · {placeText(a.made_for)} <MediaBadge of={a} />
                              </span>
                            </span>
                          </span>
                        </th>
                        <td data-label="Stored in">{tierText(a)}</td>
                        <td className="nowrap" data-label="Size">{bytesText(a.byte_size)}</td>
                        <td data-label="Rights">{humanize(a.rights_status)}</td>
                        <td className="nowrap" data-label="Retention">
                          {a.on_hold ? <span className="badge badge-hold">Legal hold</span> : a.expires_at ? <>until {a.expires_at.slice(0, 10)}</> : "not reported"}
                        </td>
                        <td data-label="State">
                          <div>
                            {stateText(a)}
                            {a.in_use ? <div className="cell-sub">In use: {a.in_use_reason ?? "current content"}</div> : null}
                            {a.expired_by_date && a.state === "ACTIVE" ? <div className="cell-sub">Retention time is over</div> : null}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              )}
              <div style={{ padding: "0.75rem 1.25rem" }}>
                <Pager total={d.total} limit={d.limit} offset={d.offset} onChange={setOffset} testId="library-pager" />
              </div>
              {large ? <LibraryLightbox items={d.items.filter(playable)} at={at} sha={large} onPick={setLarge} onClose={() => setLarge(null)} /> : null}
            </>
          )
        }
      </SectionGate>
    </section>
  );
}

const playable = (a: LibraryAsset) => a.state === "ACTIVE" && ["image", "video", "audio"].includes(a.kind);

function libraryItem(a: LibraryAsset, at: LibraryScope): ViewerItem {
  return {
    id: a.sha256,
    label: fileName(a),
    kind: a.kind,
    mime: a.mime_type,
    url: playable(a) ? libraryFileUrl(at, a.sha256, "preview") : null,
    downloadUrl: a.state === "ACTIVE" ? libraryFileUrl(at, a.sha256, "download") : null,
    media_status: a.media_status,
    synthetic: a.synthetic,
  };
}

function LibraryLightbox({ items, at, sha, onPick, onClose }: { items: LibraryAsset[]; at: LibraryScope; sha: string; onPick: (sha: string) => void; onClose: () => void }) {
  const files = items.map((a) => libraryItem(a, at));
  const index = files.findIndex((f) => f.id === sha);
  return index < 0 ? null : <Lightbox items={files} index={index} onIndex={(i) => onPick(files[i].id)} onClose={onClose} />;
}

function Thumb({ a, at, fill = false }: { a: LibraryAsset; at: LibraryScope; fill?: boolean }) {
  const [broken, setBroken] = useState(false);
  const url = a.kind === "image" && a.state === "ACTIVE" && !broken ? libraryFileUrl(at, a.sha256, "preview") : null;
  return (
    <span className="media-thumb with-badge" style={fill ? { width: "100%" } : { width: 64, minWidth: 64, height: 40, aspectRatio: "auto", borderRadius: 6 }}>
      {url ? (
        // eslint-disable-next-line @next/next/no-img-element -- same-origin BFF preview, authorized per read
        <img src={url} alt="" loading="lazy" onError={() => setBroken(true)} />
      ) : (
        <Icon name="file" size={16} />
      )}
      {fill ? <MediaBadge of={a} corner /> : null}
    </span>
  );
}

type Ask = "hold" | "release" | "delete" | "request_purge" | "purge";

function Detail({ mode, at, sha, rights, onBack, onOpen }: { mode: ApiMode; at: LibraryScope; sha: string; rights: Rights; onBack: () => void; onOpen: (sha: string) => void }) {
  const { tenant, brand } = at;
  const load = useCallback(() => mediaLibraryApi.detail({ tenant, brand }, sha), [tenant, brand, sha]);
  const one = useSandbox<LibraryAssetDetail>(mode, load);
  const a = useAction();
  const [ask, setAsk] = useState<Ask | null>(null);
  const [confirm, setConfirm] = useState("");
  const confirmId = useId();
  const act = async (fn: () => Promise<unknown>, done: string) => {
    const ok = await a.run(async () => {
      await fn();
      return done;
    });
    setAsk(null);
    setConfirm("");
    if (ok || ask === "purge") one.refresh(); // a removal that failed has changed the record
  };
  const lifecycle = (action: "soft_delete" | "restore" | "request_purge", reason: string | null) => creativeApi.lifecycleChange(sha, { action, brand_id: brand, reason }, intentKey("media-lifecycle"));
  return (
    <div className="stack" data-testid="library-detail" data-sha={sha}>
      <div>
        <button type="button" className="btn btn-sm" onClick={onBack} data-testid="library-back">
          <Icon name="arrow" size={14} /> All files
        </button>
      </div>
      <SectionGate state={one.state} retry={one.retry} what="File" testId="library-detail-state">
        {(d) => {
          const active = d.state === "ACTIVE";
          const buttons = [
            rights.write && d.upload?.retryable && d.upload.state !== "STORED" ? (
              <button key="retry" type="button" className="btn btn-sm btn-primary" disabled={a.busy} onClick={() => act(() => mediaLibraryApi.retryUpload(brand, sha), "The upload was tried again.")} data-testid="library-retry-upload">
                Try the upload again
              </button>
            ) : null,
            rights.write && active && d.tier === "WORKING" && !d.upload ? (
              <button key="reuse" type="button" className="btn btn-sm" disabled={a.busy} onClick={() => act(() => mediaLibraryApi.reusable(brand, sha), "Kept as a reusable asset in the managed store.")} data-testid="library-reusable">
                Keep as a reusable asset
              </button>
            ) : null,
            rights.hold ? (
              <button key="hold" type="button" className="btn btn-sm" disabled={a.busy} onClick={() => setAsk(d.on_hold ? "release" : "hold")} data-testid="library-hold">
                {d.on_hold ? "Release legal hold" : "Place legal hold"}
              </button>
            ) : null,
            rights.write && active && !d.on_hold && !d.in_use ? (
              <button key="delete" type="button" className="btn btn-sm" disabled={a.busy} onClick={() => setAsk("delete")} data-testid="library-delete">
                Delete
              </button>
            ) : null,
            rights.write && d.state === "SOFT_DELETED" ? (
              <button key="restore" type="button" className="btn btn-sm" disabled={a.busy} onClick={() => act(() => lifecycle("restore", null), "Restored.")} data-testid="library-restore">
                Restore
              </button>
            ) : null,
            rights.write && (d.state === "SOFT_DELETED" || d.state === "EXPIRED") && !d.on_hold && !d.in_use ? (
              <button key="rp" type="button" className="btn btn-sm" disabled={a.busy} onClick={() => setAsk("request_purge")} data-testid="library-request-purge">
                Ask for permanent removal
              </button>
            ) : null,
            rights.purge && (d.state === "PURGE_PENDING" || (d.state === "PURGED" && d.file_left)) && !d.on_hold ? (
              <button key="purge" type="button" className="btn btn-sm btn-danger" disabled={a.busy} onClick={() => setAsk("purge")} data-testid="library-purge">
                {d.state === "PURGED" ? "Remove the file again" : "Remove permanently"}
              </button>
            ) : null,
          ].filter(Boolean);
          return (
            <>
              <section className="card" aria-labelledby={`${confirmId}-h`}>
                <div className="card-head">
                  <h2 id={`${confirmId}-h`}>{fileName(d)}</h2>
                </div>
                <div className="card-body stack">
                  {active ? <Preview d={d} at={at} /> : <p className="muted">The file cannot be opened: {stateText(d).toLowerCase()}.</p>}
                  <dl className="kv">
                    <Kv
                      label="Made for"
                      value={d.content?.content_id ? <Link href={contentHref(d.content.content_id, tenant)}>{d.content.title ?? "Open the content"}</Link> : (d.content?.title ?? "No content is recorded for this file")}
                      testId="library-detail-content"
                    />
                    <Kv label="Page or channel" value={d.made_for ? `${placeText(d.made_for)} (${basisText(d.made_for)})` : placeText(null)} testId="library-detail-place" />
                    <Kv label="For whom" value={d.made_for?.audience ?? (d.made_for ? "Not written for this page or channel yet" : "Known when the page or channel is named")} testId="library-detail-audience" />
                    <Kv label="Made by" value={d.made_by ? <Link href={executionHref(d.made_by.kind, d.made_by.id, tenant)}>Open the run that made it</Link> : null} testId="library-detail-run" />
                    <Kv label="Origin and release" value={<MediaBadge of={d} long />} testId="library-detail-output" />
                    <Kv label="Stored as" value={d.label || null} />
                    <Kv label="Stored in" value={tierText(d)} testId="library-detail-tier" />
                    <Kv label="Purpose" value={d.asset_role ? roleName(d.asset_role) : null} />
                    <Kv label="Type and size" value={`${d.mime_type ?? d.kind}, ${bytesText(d.byte_size)}${d.width && d.height ? `, ${d.width}×${d.height}` : ""}${d.duration_ms ? `, ${(d.duration_ms / 1000).toFixed(1)} s` : ""}`} />
                    <Kv label="Added" value={`${formatUtc(d.created_at)} by ${d.registered_by}`} />
                    <Kv label="Source" value={`${d.source === "sandbox_rendered" ? "Made on this server" : humanize(d.source)}${d.synthetic ? " (synthetic)" : ""}`} />
                    <Kv label="Rights" value={`${humanize(d.rights.status)}${d.rights.reasons.length ? `: ${d.rights.reasons.join("; ")}` : ""}`} testId="library-detail-rights" />
                    <Kv label="Allowed uses" value={d.rights.uses.join(", ")} />
                    <Kv label="State" value={stateText(d)} testId="library-detail-state-label" />
                    {d.state === "PURGED" ? <Kv label="File removed" value={d.removed_at ? formatUtc(d.removed_at) : d.file_left ? "Not yet" : "The time is not recorded"} testId="library-detail-removed" /> : null}
                    <Kv label="Retention" value={`${formatInt(d.retention_days)} days${d.expires_at ? `, until ${d.expires_at.slice(0, 10)}` : ""}${d.expired_by_date ? " (over)" : ""}`} testId="library-detail-retention" />
                    <Kv label="Legal hold" value={d.on_hold ? "Yes: the file cannot be deleted, expired or purged" : "No"} testId="library-detail-hold" />
                    <Kv label="In use" value={d.used_by.length ? d.used_by.map((u) => u.reason).join("; ") : "No current content uses it"} testId="library-detail-use" />
                    <Kv label="SHA-256" value={<code style={{ overflowWrap: "anywhere" }}>{d.sha256}</code>} />
                  </dl>
                  {d.upload ? (
                    <p className="small" style={{ margin: 0 }}>
                      Upload: <span className={`badge ${UPLOAD_BADGE[d.upload.state]}`}>{UPLOAD_LABEL[d.upload.state]}</span> after {d.upload.attempts} attempt(s)
                      {d.upload.last_code ? (
                        <>
                          , last answer <code>{d.upload.last_code}</code>
                        </>
                      ) : null}
                      .
                    </p>
                  ) : null}
                  {buttons.length ? <div className="btn-row">{buttons}</div> : null}
                  {rights.write || rights.purge ? <NamePlace key={`${sha}|${d.made_for?.named_at ?? ""}`} d={d} busy={a.busy} onSave={(property) => void act(() => mediaLibraryApi.madeFor(brand, sha, property), "Recorded for which page or channel this file is.")} /> : null}
                  <ActionStatus a={a} testId="library-action" />
                </div>
              </section>
              <Versions mode={mode} at={at} d={d} current={sha} onOpen={onOpen} />
              <section className="card" aria-label="History">
                <div className="card-head">
                  <h2>History</h2>
                </div>
                <div className="card-body">
                  <ul className="small" style={{ margin: 0 }} data-testid="library-history">
                    {d.holds.map((x, i) => (
                      <li key={`h${i}`}>
                        {formatUtc(x.created_at)}: legal hold {x.action === "PLACE" ? "placed" : "released"} by {x.actor_id}: {x.reason}
                      </li>
                    ))}
                    {(d.removals ?? []).map((x, i) => (
                      <li key={`r${i}`} data-testid="library-removal">
                        {formatUtc(x.created_at)}: {x.removed ? `the file was removed by ${x.actor_id}` : `${x.actor_id} tried to remove the file, and it stayed: ${x.why ?? "no reason recorded"}`}
                      </li>
                    ))}
                    {d.history.map((x) => (
                      <li key={x.event_id}>
                        {formatUtc(x.created_at)}: {x.event === "PURGED" ? "Permanent removal recorded" : humanize(x.event)} by {x.actor_id}
                        {x.reason ? `: ${x.reason}` : ""}
                      </li>
                    ))}
                  </ul>
                  {d.holds.length + d.history.length === 0 ? <p className="muted small">No event recorded.</p> : null}
                </div>
              </section>
            </>
          );
        }}
      </SectionGate>
      {ask === "hold" || ask === "release" ? (
        <ReasonDialog title={ask === "hold" ? "Place a legal hold" : "Release the legal hold"} confirmLabel={ask === "hold" ? "Place hold" : "Release hold"} busy={a.busy} onCancel={() => setAsk(null)} onConfirm={(reason) => act(() => mediaLibraryApi.hold(brand, sha, ask === "hold" ? "PLACE" : "RELEASE", reason), ask === "hold" ? "The legal hold is in place." : "The legal hold was released.")} testId="library-hold-dialog">
          <p className="small">{ask === "hold" ? "While the hold exists, nobody can delete, expire or purge this file." : "The normal retention rules apply to this file again."}</p>
        </ReasonDialog>
      ) : null}
      {ask === "delete" || ask === "request_purge" ? (
        <ReasonDialog title={ask === "delete" ? "Delete this file" : "Ask for permanent removal"} confirmLabel={ask === "delete" ? "Delete" : "Ask for removal"} tone="danger" busy={a.busy} onCancel={() => setAsk(null)} onConfirm={(reason) => act(() => lifecycle(ask === "delete" ? "soft_delete" : "request_purge", reason), ask === "delete" ? "Deleted. The file can be restored." : "A client administrator can now remove the file permanently.")} testId="library-delete-dialog">
          <p className="small">{ask === "delete" ? "The file is no longer served. It can be restored." : "The file stays stored until a client administrator removes it."}</p>
        </ReasonDialog>
      ) : null}
      {ask === "purge" ? (
        <ReasonDialog title="Remove this file permanently" confirmLabel="Remove permanently" tone="danger" busy={a.busy} confirmDisabled={confirm.trim().toLowerCase() !== sha.slice(0, 12)} onCancel={() => (setAsk(null), setConfirm(""))} onConfirm={(reason) => act(() => mediaLibraryApi.purge({ brand_id: brand, confirm: confirm.trim().toLowerCase(), reason }, sha), "The file was removed.")} testId="library-purge-dialog">
          <p className="small">
            This cannot be undone. To confirm, type the first 12 characters of the file&apos;s hash: <code>{sha.slice(0, 12)}</code>
          </p>
          <div className="field">
            <label htmlFor={confirmId}>First 12 characters</label>
            <input id={confirmId} className="input" autoComplete="off" maxLength={12} value={confirm} onChange={(e) => setConfirm(e.target.value)} data-testid="library-purge-confirm" />
          </div>
        </ReasonDialog>
      ) : null}
    </div>
  );
}

const ALL_PLACES = "*";

/** A person says for which page or channel the file is. The earlier answer stays on record. */
function NamePlace({ d, busy, onSave }: { d: LibraryAssetDetail; busy: boolean; onSave: (property: string | null) => void }) {
  const id = useId();
  const now = d.made_for ? (d.made_for.property_id ?? ALL_PLACES) : "";
  const [v, setV] = useState(now);
  return (
    <form className="row" style={{ flexWrap: "wrap", alignItems: "end", gap: "0.5rem" }} onSubmit={(e) => { e.preventDefault(); if (v && v !== now) onSave(v === ALL_PLACES ? null : v); }}>
      <div className="field">
        <label htmlFor={id}>For which page or channel is it?</label>
        <select id={id} className="select" value={v} disabled={busy} onChange={(e) => setV(e.target.value)} data-testid="library-place">
          {now ? null : <option value="">Choose…</option>}
          {d.properties.map((p) => <option key={p.property_id} value={p.property_id}>{withKind(p.name, p.kind)}</option>)}
          {d.made_for?.property_id && !d.properties.some((p) => p.property_id === d.made_for?.property_id) ? <option value={d.made_for.property_id}>{placeText(d.made_for)} (archived)</option> : null}
          <option value={ALL_PLACES}>The whole brand</option>
        </select>
      </div>
      <button type="submit" className="btn btn-sm" disabled={busy || !v || v === now} data-testid="library-place-save">Save</button>
    </form>
  );
}

function Preview({ d, at }: { d: LibraryAssetDetail; at: LibraryScope }) {
  const [large, setLarge] = useState(false);
  const item = libraryItem(d, at);
  return (
    <div className="stack" data-testid="library-preview">
      <FileView item={item} onOpen={() => setLarge(true)} />
      {large ? <Lightbox items={[item]} index={0} onIndex={() => undefined} onClose={() => setLarge(false)} /> : null}
      <p className="small" style={{ margin: 0 }}>
        <a href={libraryFileUrl(at, d.sha256, "download") ?? undefined} download data-testid="library-download">
          Download file
        </a>
      </p>
    </div>
  );
}

/** Another version of the same file beside this one. */
function CompareFiles({ mode, at, d, sha }: { mode: ApiMode; at: LibraryScope; d: LibraryAssetDetail; sha: string }) {
  const { tenant, brand } = at;
  const load = useCallback(() => mediaLibraryApi.detail({ tenant, brand }, sha), [tenant, brand, sha]);
  const other = useSandbox<LibraryAssetDetail>(mode, load);
  const version = (x: LibraryAssetDetail) => d.versions.find((v) => v.sha256 === x.sha256)?.version;
  const side = (x: LibraryAssetDetail, name: string) => (
    <div className="stack" data-testid="library-compare-side">
      <strong>
        {name}
        {version(x) ? ` · version ${version(x)}` : ""}
      </strong>
      {x.state === "ACTIVE" ? <FileView item={libraryItem(x, at)} /> : <p className="muted">The file cannot be opened: {STATE_LABEL[x.state].toLowerCase()}.</p>}
      <span className="small muted">
        {formatUtc(x.created_at)} · {bytesText(x.byte_size)}
        {x.width && x.height ? ` · ${x.width}×${x.height}` : ""} <MediaBadge of={x} />
      </span>
    </div>
  );
  return (
    <SectionGate state={other.state} retry={other.retry} what="The other version" testId="library-compare-state" rows={1}>
      {(o) => (
        <div className="compare-files" data-testid="library-compare">
          {side(d, "This file")}
          {side(o, "Compared with")}
        </div>
      )}
    </SectionGate>
  );
}

function Versions({ mode, at, d, current, onOpen }: { mode: ApiMode; at: LibraryScope; d: LibraryAssetDetail; current: string; onOpen: (sha: string) => void }) {
  const [compare, setCompare] = useState<string | null>(null);
  const link = (sha: string, text: string) =>
    sha === current ? (
      <strong>{text} (this file)</strong>
    ) : (
      <button type="button" className="btn btn-ghost btn-sm" style={{ padding: 0 }} onClick={() => onOpen(sha)}>
        {text}
      </button>
    );
  const related = (title: string, items: LibraryAssetDetail["made_from"]) =>
    items.length ? (
      <div>
        <h3>{title}</h3>
        <ul className="small" style={{ margin: 0 }}>
          {items.map((x) => (
            <li key={x.sha256}>
              {link(x.sha256, fileName(x))}
            </li>
          ))}
        </ul>
      </div>
    ) : null;
  const none = !d.versions.length && !d.made_from.length && !d.made_into.length && !d.made_from_unregistered.length;
  return (
    <section className="card" aria-label="Versions">
      <div className="card-head">
        <h2>Versions and origin</h2>
      </div>
      <div className="card-body stack" data-testid="library-versions">
        {none ? <p className="muted small">No other version and no source file is recorded.</p> : null}
        {d.versions.length ? (
          <ol className="small" style={{ margin: 0 }}>
            {d.versions.map((v) => (
              <li key={`${v.production_run_id}/${v.sha256}`} data-testid="library-version">
                Version {v.version}: {link(v.sha256, shortId(v.sha256, 12))}
                {v.current ? " · current" : ""} · {formatUtc(v.created_at)}{" "}
                {v.sha256 !== current ? (
                  <button type="button" className="btn btn-sm" aria-pressed={compare === v.sha256} onClick={() => setCompare(compare === v.sha256 ? null : v.sha256)} data-testid="library-compare-open">
                    Compare
                  </button>
                ) : null}
              </li>
            ))}
          </ol>
        ) : null}
        {compare ? <CompareFiles key={compare} mode={mode} at={at} d={d} sha={compare} /> : null}
        {related("Made from", d.made_from)}
        {d.made_from_unregistered.length ? <p className="small muted">{d.made_from_unregistered.length} source file(s) are not in the library.</p> : null}
        {related("Used to make", d.made_into)}
      </div>
    </section>
  );
}

// ---- usage, duplicates, uploads -------------------------------------------------------------------------------------
function Usage({ mode, tenant }: { mode: ApiMode; tenant: string | null }) {
  const load = useCallback(() => mediaLibraryApi.usage(tenant), [tenant]);
  const u = useSandbox<LibraryUsage>(mode, load);
  return (
    <section className="card" aria-label="Usage by brand">
      <SectionGate state={u.state} retry={u.retry} what="Usage by brand" testId="library-brands-state">
        {(d) =>
          d.brands.length === 0 ? (
            <EmptyState title="No brand" testId="library-usage-empty" />
          ) : (
            <div className="table-wrap">
              <table data-testid="library-brand-usage">
                <caption>Storage used by each brand</caption>
                <thead>
                  <tr>
                    {["Brand", "Total", "Managed store", "Local storage", "By type", "Not named", "Legal holds", "Uploads"].map((h) => (
                      <th key={h} scope="col">
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {d.brands.map((b) => (
                    <tr key={b.brand_id}>
                      <th scope="row">{b.brand_name}</th>
                      {[b.total, b.managed, b.working].map((x, i) => (
                        <td key={i}>
                          {formatInt(x.files)} files
                          <span className="cell-sub">{bytesText(x.bytes)}</span>
                        </td>
                      ))}
                      <td className="small">{b.by_kind.map((k) => `${humanize(k.kind)}: ${k.files} (${bytesText(k.bytes)})`).join(", ") || "none"}</td>
                      <td>{formatInt(b.unnamed)}</td>
                      <td>{b.on_hold}</td>
                      <td>
                        {b.uploads_open} open, {b.uploads_failed} failed
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        }
      </SectionGate>
    </section>
  );
}

function Duplicates({ mode, tenant }: { mode: ApiMode; tenant: string | null }) {
  const [offset, setOffset] = useState(0);
  const load = useCallback(() => mediaLibraryApi.duplicates(tenant, LIMIT, offset), [tenant, offset]);
  const u = useSandbox<LibraryDuplicates>(mode, load);
  return (
    <section className="card" aria-label="Duplicates">
      <div className="card-body">
        <p className="small muted" style={{ margin: 0 }}>
          The same content (byte for byte) stored for more than one brand. Within one brand a file is stored once. Nothing is removed automatically: each brand keeps its own copy, rights and retention.
        </p>
      </div>
      <SectionGate state={u.state} retry={u.retry} what="Duplicates" testId="library-duplicates-state">
        {(d) =>
          d.items.length === 0 ? (
            <EmptyState title="No duplicate content" testId="library-duplicates-empty">
              {d.brands_compared < 2 ? "Only one brand is in scope, so there is nothing to compare." : `${d.brands_compared} brands were compared.`}
            </EmptyState>
          ) : (
            <div className="card-body stack" data-testid="library-duplicates">
              <p style={{ margin: 0 }}>
                {formatInt(d.total)} file(s) are stored more than once. The extra copies use {bytesText(d.extra_bytes)}.
              </p>
              <ul className="stack" style={{ margin: 0 }}>
                {d.items.map((x) => (
                  <li key={x.sha256}>
                    <code>{shortId(x.sha256, 12)}</code> · {humanize(x.kind)} · {bytesText(x.byte_size)} each
                    <ul className="small">
                      {x.copies.map((c) => (
                        <li key={c.brand_id}>
                          {c.brand_name}: {c.label || "no name"} ({formatUtc(c.created_at)})
                        </li>
                      ))}
                    </ul>
                  </li>
                ))}
              </ul>
              <Pager total={d.total} limit={d.limit} offset={d.offset} onChange={setOffset} testId="library-duplicates-pager" />
            </div>
          )
        }
      </SectionGate>
    </section>
  );
}

function Uploads({ mode, at, rights }: { mode: ApiMode; at: LibraryScope; rights: Rights }) {
  const { tenant, brand } = at;
  const [state, setState] = useState("");
  const [offset, setOffset] = useState(0);
  const id = useId();
  const load = useCallback(() => mediaLibraryApi.uploads({ tenant, brand }, state, LIMIT, offset), [tenant, brand, state, offset]);
  const u = useSandbox<LibraryUploads>(mode, load);
  const a = useAction();
  const [check, setCheck] = useState<LibraryReconcile | null>(null);
  const sync = () =>
    a.run(async () => {
      const r = await mediaLibraryApi.runUploads(brand);
      u.refresh();
      const parts = [`${r.collected} approved file(s) added to the library`];
      if (!r.managed_store) parts.push("no managed store is selected, so nothing was uploaded");
      else parts.push(`${r.stored} uploaded`, `${r.failed.length} failed`);
      if (r.open_tasks) parts.push(`${r.open_tasks} still open`);
      if (r.stopped_by) parts.push(`stopped by ${r.stopped_by}`);
      if (r.missing_files.length) parts.push(`${r.missing_files.length} file(s) are missing on disk`);
      if (r.unregistered_real.length) parts.push(`${r.unregistered_real.length} real file(s) have no rights record and were left out`);
      return `${parts.join("; ")}.`;
    });
  const reconcile = () =>
    a.run(async () => {
      setCheck(await mediaLibraryApi.reconcile({ tenant, brand }));
      return null;
    });
  const register = () =>
    a.run(async () => {
      const r = await mediaLibraryApi.registerFound(brand);
      setCheck(await mediaLibraryApi.reconcile({ tenant, brand }));
      return `${r.registered} file(s) added to the library.`;
    });
  return (
    <div className="stack">
      <section className="card" aria-label="Uploads">
        <div className="toolbar">
          <div className="field">
            <label htmlFor={id}>Upload state</label>
            <select id={id} className="select" value={state} onChange={(e) => (setOffset(0), setState(e.target.value))} data-testid="library-uploads-filter">
              <option value="">All</option>
              {Object.entries(UPLOAD_LABEL).map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </select>
          </div>
          {rights.write ? (
            <button type="button" className="btn btn-primary" style={{ alignSelf: "end" }} disabled={a.busy} onClick={sync} data-testid="library-sync">
              {a.busy ? "Working…" : "Collect approved files and upload"}
            </button>
          ) : null}
          <button type="button" className="btn" style={{ alignSelf: "end" }} disabled={a.busy} onClick={reconcile} data-testid="library-reconcile">
            Compare records with files
          </button>
        </div>
        <div style={{ padding: "0 1.25rem" }}>
          <ActionStatus a={a} testId="library-uploads-action" />
        </div>
        <SectionGate state={u.state} retry={u.retry} what="Uploads" testId="library-uploads-state">
          {(d) =>
            d.items.length === 0 ? (
              <EmptyState title={state ? "No upload in this state" : "No uploads yet"} testId="library-uploads-empty">
                Finished files of approved content are uploaded here when a managed store is selected.
              </EmptyState>
            ) : (
              <>
                <div className="table-wrap">
                  <table data-testid="library-uploads">
                    <caption>Uploads to the managed store</caption>
                    <thead>
                      <tr>
                        {["File", "Why", "State", "Attempts", "Last change"].map((h) => (
                          <th key={h} scope="col">
                            {h}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {d.items.map((t) => (
                        <tr key={t.task_id}>
                          <th scope="row">
                            <code>{shortId(t.sha256, 12)}</code> {t.asset_role ? roleName(t.asset_role) : ""}
                          </th>
                          <td>{t.reason === "FINAL_DELIVERABLE" ? "Finished file" : "Reusable asset"}</td>
                          <td>
                            <span className={`badge ${UPLOAD_BADGE[t.state]}`}>{UPLOAD_LABEL[t.state]}</span>
                            {t.last_code ? (
                              <span className="cell-sub">
                                <code>{t.last_code}</code>
                                {t.retryable ? "" : " (a retry cannot help)"}
                              </span>
                            ) : null}
                          </td>
                          <td>{t.attempts}</td>
                          <td>{formatUtc(t.updated_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div style={{ padding: "0.75rem 1.25rem" }}>
                  <Pager total={d.total} limit={d.limit} offset={d.offset} onChange={setOffset} testId="library-uploads-pager" />
                </div>
              </>
            )
          }
        </SectionGate>
      </section>
      {check ? (
        <section className="card" aria-label="Comparison of records and files" data-testid="library-reconcile-result">
          <div className="card-body stack">
            <p style={{ margin: 0 }}>
              {formatInt(check.records)} record(s) and {formatInt(check.files)} local file(s) were compared. {check.managed_not_checked ? `${formatInt(check.managed_not_checked)} file(s) in the managed store were not checked${check.managed_state === "NOT_REACHED" ? ": it did not answer" : ", because this comparison does not contact the provider"}.` : ""}
            </p>
            {check.managed_state === "COMPARED" || check.managed_state === "PARTLY" ? (
              <p style={{ margin: 0 }} data-testid="library-reconcile-managed">
                The managed store lists {formatInt(check.managed_files)} file(s){check.managed_state === "PARTLY" ? "; the list was too long to read to its end" : ""}. <strong>{formatInt(check.managed_missing_total)}</strong> recorded file(s) are missing there, <strong>{formatInt(check.managed_different_total)}</strong> differ from the record, <strong>{formatInt(check.managed_unregistered_total)}</strong> have no record.
              </p>
            ) : null}
            <p style={{ margin: 0 }}>
              <strong>{formatInt(check.missing_files_total)}</strong> recorded file(s) are missing on disk. <strong>{formatInt(check.unregistered_files_total)}</strong> file(s) on disk have no record.
            </p>
            {check.missing_files.length ? (
              <ul className="small" style={{ margin: 0 }}>
                {check.missing_files.map((x) => (
                  <li key={x.sha256}>
                    Missing: {x.label || shortId(x.sha256, 12)} (<code>{shortId(x.sha256, 12)}</code>)
                  </li>
                ))}
              </ul>
            ) : null}
            {check.unregistered_files_total > 0 && rights.write ? (
              <div>
                <button type="button" className="btn" disabled={a.busy} onClick={register} data-testid="library-register-found">
                  Add the files without a record
                </button>
              </div>
            ) : null}
          </div>
        </section>
      ) : null}
    </div>
  );
}
