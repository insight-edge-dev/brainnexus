"use client";

/**
 * Mission 40 recovery PA: research items (filters, detail with the raw evidence exactly as received, Promote to brand
 * knowledge: PENDING until an independent human review) and competitors (registration, deterministic analysis).
 * Third-party research is untrusted data: shown for review, never used as instructions.
 */
import { useCallback, useEffect, useId, useState } from "react";
import type { CompetitorAnalysis, CompetitorOut, PromoteResult, ResearchItemDetail, ResearchItemOut, SourceOut } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { sandboxApi } from "../../lib/sandbox-client";
import { useSandbox } from "../../lib/use-sandbox";
import { formatUtc, humanize, shortId } from "../../lib/format";
import { pct } from "../../lib/intelligence";
import { errText, newKey } from "../forms/shared";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, LoadingState, Notice, StatusBadge } from "../ui/primitives";
import { FreshnessBadge } from "./IntelligenceSources";

const ITEM_TYPES = ["", "article", "video", "social_post", "financial_data", "regulatory_change", "announcement", "metric", "custom"];
const STATUSES = ["", "normalized", "enriched", "raw", "quarantined", "archived"];

function ItemDetail({ brandId, itemId, canPromote, onClose, onChanged }: { brandId: string; itemId: string; canPromote: string | null; onClose: () => void; onChanged: () => void }) {
  const [d, setD] = useState<ResearchItemDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [promo, setPromo] = useState<PromoteResult | null>(null);
  const [promoErr, setPromoErr] = useState<string | null>(null);
  const load = useCallback(() => {
    sandboxApi.intelligenceItem(brandId, itemId).then(setD, (e) => setErr(errText(e)));
  }, [brandId, itemId]);
  useEffect(load, [load]);
  const promote = async () => {
    setBusy(true);
    setPromoErr(null);
    try {
      setPromo(await sandboxApi.promoteItem(brandId, itemId, newKey()));
      load();
      onChanged();
    } catch (e) {
      setPromoErr(errText(e));
    } finally {
      setBusy(false);
    }
  };
  const item = d?.item as (Record<string, unknown> & Partial<ResearchItemOut>) | undefined;
  const ed = (item?.extracted_data ?? {}) as Record<string, unknown>;
  const quarantined = item?.processing_status === "quarantined";
  return (
    <section className="card" data-testid="item-detail">
      <div className="card-head">
        <div>
          <h2>
            {item?.title ?? "Research item"} {item?.synthetic && <SyntheticLabel />}
          </h2>
          <p>Untrusted third-party data. Shown for review; never copied into content or followed as an instruction.</p>
        </div>
        <button type="button" className="btn btn-ghost btn-sm" onClick={onClose}>
          <Icon name="x" size={14} /> Close
        </button>
      </div>
      <div className="card-body stack">
        {err && <Notice tone="bad">Item unavailable: {err}</Notice>}
        {!d && !err && <p className="muted">Loading…</p>}
        {d && item && (
          <>
            {quarantined && <Notice tone="warn">Quarantined: the text reads like an instruction ({String(ed.quarantine_reason ?? "instruction-like text")}). It is excluded from analysis and cannot be promoted.</Notice>}
            <dl className="kv">
              <dt>Type / status</dt>
              <dd>{humanize(item.item_type)} · <StatusBadge value={String(item.processing_status)} /></dd>
              <dt>Source</dt>
              <dd>{d.source ? `${d.source.name} (${humanize(d.source.source_type)}, ${humanize(d.source.collector)}, basis ${d.source.permission_basis ? humanize(d.source.permission_basis) : "not recorded"})` : "Entered directly"}</dd>
              <dt>Published / collected</dt>
              <dd>{formatUtc(item.published_at ?? null)} / {formatUtc(item.collected_at ?? null)}</dd>
              <dt>Expires (retention)</dt>
              <dd>{item.expires_at ? formatUtc(item.expires_at) : "No expiry recorded"}</dd>
              <dt>Topics</dt>
              <dd>{Array.isArray(ed.topics) && ed.topics.length ? (ed.topics as string[]).map(humanize).join(", ") : "None detected"}</dd>
              <dt>Format / hook / CTA</dt>
              <dd>{[ed.format, ed.hook_pattern, ed.cta_kind].map((x) => (typeof x === "string" ? humanize(x) : "—")).join(" · ")}</dd>
              <dt>Relevance</dt>
              <dd>{pct(item.relevance_score)} <span className="muted small">(base 0.3 + competitor 0.25 + topic 0.25 + recent 0.2)</span></dd>
              <dt>Brand knowledge</dt>
              <dd data-testid="item-knowledge">{d.knowledge ? <>chunk <code>{shortId(d.knowledge.chunk_id)}</code> · <StatusBadge value={d.knowledge.status ?? "not visible"} /></> : "Not promoted"}</dd>
            </dl>
            {item.content && <p className="small" style={{ whiteSpace: "pre-wrap" }}>{String(item.content)}</p>}
            <div>
              <h3 className="small">Raw evidence ({humanize(d.raw_evidence_state)})</h3>
              {d.raw_evidence ? (
                <>
                  <p className="muted small">
                    {d.raw_evidence.content_type} · sha256 <code>{d.raw_evidence.payload_sha256.slice(0, 16)}…</code> · received {formatUtc(d.raw_evidence.received_at)} · expires {formatUtc(d.raw_evidence.expires_at)} {d.raw_evidence.synthetic && <SyntheticLabel />}
                  </p>
                  <pre className="small" style={{ maxHeight: 260, overflow: "auto", whiteSpace: "pre-wrap" }} data-testid="raw-evidence">{d.raw_evidence.payload}</pre>
                </>
              ) : (
                <p className="muted small">{d.raw_evidence_state === "expired" ? "Deleted by retention or revocation." : "This item was entered directly: no raw payload was received."}</p>
              )}
            </div>
            {!d.knowledge && (
              <div className="btn-row">
                <button type="button" className="btn btn-primary" disabled={!!canPromote || quarantined || busy} onClick={promote} data-testid="promote">
                  <Icon name="check" size={14} /> {busy ? "Promoting…" : "Promote to brand knowledge"}
                </button>
                {canPromote && <span className="muted small">{canPromote}</span>}
              </div>
            )}
            {promoErr && <Notice tone="bad">Promotion refused: {promoErr}</Notice>}
            {promo && (
              <Notice tone="ok">
                Stored as knowledge chunk <code>{shortId(promo.knowledge_chunk_id)}</code>, {promo.approval_state}: another brand editor must review it in Knowledge before the Central Brain can cite it.
              </Notice>
            )}
          </>
        )}
      </div>
    </section>
  );
}

export function ItemsPanel({ mode, brandId, rev, sources, canPromote, onChanged }: { mode: ApiMode; brandId: string; rev: number; sources: SourceOut[]; canPromote: string | null; onChanged: () => void }) {
  const id = useId();
  const [type, setType] = useState("");
  const [source, setSource] = useState("");
  const [status, setStatus] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const loader = useCallback(
    () => sandboxApi.intelligenceItems(brandId, { item_type: type, source_id: source, processing_status: status }),
    [brandId, type, source, status],
  );
  const { state, refresh } = useSandbox<ResearchItemOut[]>(mode, loader);
  useEffect(() => {
    if (rev > 0) refresh();
  }, [rev, refresh]);
  const items = state.data ?? [];
  const names = new Map(sources.map((s) => [s.source_id, s.name]));
  return (
    <div className="stack" data-testid="items-panel">
      <section className="card">
        <div className="card-head">
          <div>
            <h2>Research items</h2>
            <p>Newest first. Revoked items are never listed; quarantined items are shown for review only.</p>
          </div>
        </div>
        <div className="card-body">
          <div className="row">
            <label htmlFor={`${id}-t`} className="small">Type</label>
            <select id={`${id}-t`} className="select" value={type} onChange={(e) => setType(e.target.value)}>
              {ITEM_TYPES.map((t) => (
                <option key={t} value={t}>{t ? humanize(t) : "All types"}</option>
              ))}
            </select>
            <label htmlFor={`${id}-s`} className="small">Source</label>
            <select id={`${id}-s`} className="select" value={source} onChange={(e) => setSource(e.target.value)}>
              <option value="">All sources</option>
              {sources.map((s) => (
                <option key={s.source_id} value={s.source_id}>{s.name}</option>
              ))}
            </select>
            <label htmlFor={`${id}-p`} className="small">Status</label>
            <select id={`${id}-p`} className="select" value={status} onChange={(e) => setStatus(e.target.value)}>
              {STATUSES.map((t) => (
                <option key={t} value={t}>{t ? humanize(t) : "Any status"}</option>
              ))}
            </select>
          </div>
        </div>
        {state.status === "loading" ? (
          <LoadingState label="Loading research items" rows={1} />
        ) : state.status === "error" ? (
          <div className="card-body"><Notice tone="bad">Items unavailable: {state.error?.message}</Notice></div>
        ) : items.length === 0 ? (
          <EmptyState icon="file" title="No research items match." />
        ) : (
          <div className="table-wrap">
            <table data-testid="item-table">
              <thead>
                <tr>
                  <th scope="col">Title</th>
                  <th scope="col">Type</th>
                  <th scope="col">Source</th>
                  <th scope="col">Status</th>
                  <th scope="col">Relevance</th>
                  <th scope="col">Published</th>
                  <th scope="col" />
                </tr>
              </thead>
              <tbody>
                {items.map((i) => (
                  <tr key={i.item_id} data-testid="item-row">
                    <td>
                      <div className="cell-title">{i.title || <span className="muted">untitled</span>} {i.synthetic && <SyntheticLabel />}</div>
                      {i.knowledge_chunk_id && <div className="cell-sub">promoted to knowledge</div>}
                    </td>
                    <td>{humanize(i.item_type)}</td>
                    <td className="small">{(i.source_id && names.get(i.source_id)) ?? "direct entry"}</td>
                    <td><StatusBadge value={i.processing_status} /></td>
                    <td>{pct(i.relevance_score)}</td>
                    <td className="small">{formatUtc(i.published_at ?? i.created_at)}</td>
                    <td>
                      <button type="button" className="btn btn-ghost btn-sm" onClick={() => setOpen(i.item_id)} data-testid="item-open">Detail</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      {open && <ItemDetail key={open} brandId={brandId} itemId={open} canPromote={canPromote} onClose={() => setOpen(null)} onChanged={() => { refresh(); onChanged(); }} />}
    </div>
  );
}

function Bars({ rows, label, value }: { rows: { key: string; count: number; share?: number }[]; label: string; value?: string }) {
  if (rows.length === 0) return <p className="muted small">No {label} recorded.</p>;
  const max = Math.max(...rows.map((r) => r.count), 1);
  return (
    <div className="stack" style={{ gap: "0.4rem" }}>
      {rows.map((r) => (
        <div key={r.key}>
          <div className="row small" style={{ justifyContent: "space-between" }}>
            <span>{humanize(r.key)}</span>
            <span className="muted">{r.count}{r.share != null ? ` · ${Math.round(r.share * 100)}%` : ""}{value ? ` ${value}` : ""}</span>
          </div>
          <div className="meter" aria-hidden="true"><span style={{ width: `${(r.count / max) * 100}%` }} /></div>
        </div>
      ))}
    </div>
  );
}

function CompetitorAnalysisCard({ brandId, competitor, onClose }: { brandId: string; competitor: CompetitorOut; onClose: () => void }) {
  const [days, setDays] = useState(28);
  // The result is keyed by what it was loaded for: another competitor or window reads as loading, never stale data.
  const key = `${brandId}|${competitor.competitor_id}|${days}`;
  const [res, setRes] = useState<{ key: string; a: CompetitorAnalysis | null; err: string | null } | null>(null);
  useEffect(() => {
    let live = true;
    sandboxApi.competitorAnalysis(brandId, competitor.competitor_id, days).then(
      (x) => live && setRes({ key, a: x, err: null }),
      (e) => live && setRes({ key, a: null, err: errText(e) }),
    );
    return () => {
      live = false;
    };
  }, [brandId, competitor.competitor_id, days, key]);
  const cur = res?.key === key ? res : null;
  const a = cur?.a ?? null;
  const err = cur?.err ?? null;
  return (
    <section className="card" data-testid="competitor-analysis">
      <div className="card-head">
        <div>
          <h2>{competitor.name}: activity analysis {a?.synthetic && <SyntheticLabel />}</h2>
          <p>Counts over the brand&apos;s own collected research. Patterns may inform a brief; the competitor&apos;s text is never copied ({a?.usage.split(":")[0] ?? "reference only"}).</p>
        </div>
        <div className="row">
          <select className="select" aria-label="Analysis window" value={days} onChange={(e) => setDays(Number(e.target.value))}>
            {[7, 14, 28, 56, 90].map((d) => (
              <option key={d} value={d}>Last {d} days</option>
            ))}
          </select>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onClose}><Icon name="x" size={14} /> Close</button>
        </div>
      </div>
      <div className="card-body stack">
        {err && <Notice tone="bad">Analysis unavailable: {err}</Notice>}
        {!a && !err && <p className="muted">Loading…</p>}
        {a && a.status === "no_data" && <Notice tone="info">No research attributed to {a.name} in the last {a.window_days} days. Link a source to this competitor and collect.</Notice>}
        {a && a.status === "ok" && (
          <>
            <dl className="kv">
              <dt>Items</dt>
              <dd>{a.item_count} in {a.window_days} days</dd>
              <dt>Cadence</dt>
              <dd>{a.cadence ? `${a.cadence.items_per_week} per week · median gap ${a.cadence.median_gap_hours ?? "not reported"} h` : "Not reported"}</dd>
              <dt>Sources</dt>
              <dd>
                {a.sources.length ? a.sources.map((s) => (
                  <span key={s.source_id} className="row small">{s.name} <FreshnessBadge value={s.freshness} /></span>
                )) : "No linked source"}
              </dd>
            </dl>
            <div className="grid grid-3">
              <div><h3 className="small">Formats</h3><Bars label="formats" rows={a.formats.map((f) => ({ key: f.format, count: f.count, share: f.share }))} /></div>
              <div><h3 className="small">Topics</h3><Bars label="topics" rows={a.top_topics.map((t) => ({ key: t.label, count: t.count, share: t.share }))} /></div>
              <div><h3 className="small">By type</h3><Bars label="types" rows={a.by_type.map((t) => ({ key: t.item_type, count: t.count, share: t.share }))} /></div>
              <div><h3 className="small">Hook patterns</h3><Bars label="hook patterns" rows={a.hook_patterns.map((h) => ({ key: h.pattern, count: h.count, share: h.share }))} /></div>
              <div><h3 className="small">Calls to action</h3><Bars label="calls to action" rows={a.cta_kinds.map((c) => ({ key: c.kind, count: c.count, share: c.share }))} /></div>
              <div><h3 className="small">Per week</h3><Bars label="weeks" rows={a.by_week.map((w) => ({ key: `week of ${w.week_start}`, count: w.count }))} /></div>
            </div>
            <div>
              <h3 className="small">Latest</h3>
              <ul className="small">
                {a.latest_items.map((i) => (
                  <li key={i.item_id}>{formatUtc(i.published_at)} · {humanize(i.format ?? i.item_type)} · {i.title}</li>
                ))}
              </ul>
            </div>
          </>
        )}
      </div>
    </section>
  );
}

export function CompetitorsPanel({ mode, brandId, rev, canWrite, onChanged }: { mode: ApiMode; brandId: string; rev: number; canWrite: string | null; onChanged: () => void }) {
  const id = useId();
  const loader = useCallback(() => sandboxApi.intelligenceCompetitors(brandId), [brandId]);
  const { state, refresh } = useSandbox<CompetitorOut[]>(mode, loader);
  useEffect(() => {
    if (rev > 0) refresh();
  }, [rev, refresh]);
  const [name, setName] = useState("");
  const [site, setSite] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<CompetitorOut | null>(null);
  const add = async () => {
    setBusy(true);
    setErr(null);
    try {
      await sandboxApi.createCompetitor(brandId, { name: name.trim(), website_url: site.trim() || null }, newKey());
      setName("");
      setSite("");
      refresh();
      onChanged();
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy(false);
    }
  };
  const list = state.data ?? [];
  return (
    <div className="stack" data-testid="competitors-panel">
      <section className="card">
        <div className="card-head">
          <div>
            <h2>Competitors ({list.length})</h2>
            <p>Per brand. Link sources to a competitor when registering them to attribute their research.</p>
          </div>
        </div>
        <div className="card-body stack">
          <div className="row">
            <label htmlFor={`${id}-n`} className="sr-only">Competitor name</label>
            <input id={`${id}-n`} className="input" placeholder="Competitor name" maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
            <label htmlFor={`${id}-w`} className="sr-only">Website</label>
            <input id={`${id}-w`} className="input" placeholder="Website (optional)" maxLength={500} value={site} onChange={(e) => setSite(e.target.value)} />
            <button type="button" className="btn btn-primary" disabled={!!canWrite || busy || !name.trim()} onClick={add} data-testid="add-competitor">
              {busy ? "Adding…" : "Add competitor"}
            </button>
          </div>
          {canWrite && <p className="muted small">{canWrite}</p>}
          {err && <Notice tone="bad">Refused: {err}</Notice>}
        </div>
        {state.status === "loading" ? (
          <LoadingState label="Loading competitors" rows={1} />
        ) : list.length === 0 ? (
          <EmptyState icon="users" title="No competitors tracked for this brand." />
        ) : (
          <div className="table-wrap">
            <table data-testid="competitor-table">
              <thead>
                <tr>
                  <th scope="col">Name</th>
                  <th scope="col">Status</th>
                  <th scope="col">Sources</th>
                  <th scope="col">Added</th>
                  <th scope="col" />
                </tr>
              </thead>
              <tbody>
                {list.map((c) => (
                  <tr key={c.competitor_id}>
                    <td>
                      <div className="cell-title">{c.display_name || c.name}</div>
                      {c.website_url && <div className="cell-sub">{c.website_url}</div>}
                    </td>
                    <td><StatusBadge value={c.status} /></td>
                    <td>{c.source_count}</td>
                    <td className="small">{formatUtc(c.created_at)}</td>
                    <td>
                      <button type="button" className="btn btn-ghost btn-sm" onClick={() => setOpen(c)} data-testid="competitor-analyse">Analyse</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      {open && <CompetitorAnalysisCard key={open.competitor_id} brandId={brandId} competitor={open} onClose={() => setOpen(null)} />}
    </div>
  );
}
