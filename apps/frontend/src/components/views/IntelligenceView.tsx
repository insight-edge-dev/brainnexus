"use client";

import { useCallback, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import type { BrandList } from "../../contracts/generated";
import { MOCK_WORKFLOW_BRANDS } from "../../mock/workflows";
import { sandboxApi, SandboxApiError } from "../../lib/sandbox-client";
import { useSandbox, useRetryAll } from "../../lib/use-sandbox";
import { pickBrand, useConsoleResource } from "../../lib/use-workflow";
import { formatUtc, humanize } from "../../lib/format";
import { ConnectionError } from "../ConnectionError";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, KpiCard, LoadingState, PageHeader, StatusBadge } from "../ui/primitives";
import { BrandSelect } from "../forms/shared";

interface Dashboard {
  competitor_count: number;
  source_count: number;
  active_sources: number;
  items_total: number;
  items_last_24h: number;
  items_last_7d: number;
  briefs_generated: number;
  active_trends: number;
  top_topics: string[];
  sentiment_distribution: Record<string, number>;
  source_health: unknown[];
}

interface Competitor {
  competitor_id: string;
  name: string;
  display_name: string | null;
  description: string;
  category: string;
  website_url: string | null;
  status: string;
  tags: string[];
  created_at: string;
  source_count: number;
}

interface Source {
  source_id: string;
  source_type: string;
  name: string;
  url: string | null;
  status: string;
  last_fetched_at: string | null;
  error_count: number;
  created_at: string;
}

interface ResearchItem {
  item_id: string;
  item_type: string;
  title: string | null;
  content: string | null;
  url: string | null;
  relevance_score: number;
  sentiment: string | null;
  trust: string;
  synthetic: boolean;
  created_at: string;
}

interface Brief {
  brief_id: string;
  brief_type: string;
  title: string;
  summary: string | null;
  status: string;
  generated_at: string | null;
  synthetic: boolean;
  created_at: string;
}

interface TrendSignal {
  signal_id: string;
  signal_type: string;
  title: string;
  description: string | null;
  confidence: number;
  urgency: string;
  status: string;
  created_at: string;
}

type Tab = "overview" | "competitors" | "sources" | "items" | "briefs" | "trends";

function Header({ actions }: { actions?: React.ReactNode }) {
  return (
    <PageHeader
      eyebrow="Mission 40 · Client Intelligence & Research Hub"
      title={
        <>
          Intelligence Hub <SyntheticLabel />
        </>
      }
      subtitle="Persistent, tenant-isolated research system: competitor tracking, multi-source intelligence collection, trend detection and automated briefing generation. All data is synthetic."
      actions={actions}
    />
  );
}

function DashboardKpis({ d }: { d: Dashboard }) {
  return (
    <div className="kpi-row" data-testid="intelligence-kpis">
      <KpiCard icon="users" label="Competitors" value={d.competitor_count} />
      <KpiCard icon="database" label="Sources" value={d.source_count} />
      <KpiCard icon="activity" label="Active Sources" value={d.active_sources} />
      <KpiCard icon="file" label="Research Items" value={d.items_total} />
      <KpiCard icon="clock" label="Last 24h" value={d.items_last_24h} />
      <KpiCard icon="calendar" label="Last 7d" value={d.items_last_7d} />
      <KpiCard icon="receipt" label="Briefs" value={d.briefs_generated} />
      <KpiCard icon="zap" label="Active Trends" value={d.active_trends} />
    </div>
  );
}

function CompetitorTable({ items }: { items: Competitor[] }) {
  if (items.length === 0) return <EmptyState icon="users" title="No competitors tracked yet." />;
  return (
    <table className="data-table" data-testid="competitor-table">
      <thead>
        <tr>
          <th>Name</th>
          <th>Category</th>
          <th>Status</th>
          <th>Sources</th>
          <th>Added</th>
        </tr>
      </thead>
      <tbody>
        {items.map((c) => (
          <tr key={c.competitor_id}>
            <td>
              <strong>{c.display_name || c.name}</strong>
              {c.website_url && (
                <span className="muted" style={{ marginLeft: 6, fontSize: "0.85em" }}>
                  {c.website_url}
                </span>
              )}
            </td>
            <td><code>{c.category}</code></td>
            <td><StatusBadge value={c.status} /></td>
            <td>{c.source_count}</td>
            <td>{formatUtc(c.created_at)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function SourceTable({ items }: { items: Source[] }) {
  if (items.length === 0) return <EmptyState icon="database" title="No research sources configured." />;
  return (
    <table className="data-table" data-testid="source-table">
      <thead>
        <tr>
          <th>Name</th>
          <th>Type</th>
          <th>Status</th>
          <th>Errors</th>
          <th>Last Fetched</th>
        </tr>
      </thead>
      <tbody>
        {items.map((s) => (
          <tr key={s.source_id}>
            <td>
              <strong>{s.name}</strong>
              {s.url && <span className="muted" style={{ marginLeft: 6, fontSize: "0.85em" }}>{s.url}</span>}
            </td>
            <td><code>{s.source_type}</code></td>
            <td><StatusBadge value={s.status} /></td>
            <td>{s.error_count}</td>
            <td>{s.last_fetched_at ? formatUtc(s.last_fetched_at) : <span className="muted">never</span>}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function ItemTable({ items }: { items: ResearchItem[] }) {
  if (items.length === 0) return <EmptyState icon="file" title="No research items collected." />;
  return (
    <table className="data-table" data-testid="item-table">
      <thead>
        <tr>
          <th>Title</th>
          <th>Type</th>
          <th>Sentiment</th>
          <th>Trust</th>
          <th>Relevance</th>
          <th>Collected</th>
        </tr>
      </thead>
      <tbody>
        {items.map((i) => (
          <tr key={i.item_id}>
            <td>
              {i.title || <span className="muted">untitled</span>}
              {i.synthetic && <span className="muted" style={{ marginLeft: 4, fontSize: "0.8em" }}>(synthetic)</span>}
            </td>
            <td><code>{i.item_type}</code></td>
            <td>{i.sentiment ? <StatusBadge value={i.sentiment} /> : <span className="muted">—</span>}</td>
            <td><StatusBadge value={i.trust} /></td>
            <td>{(i.relevance_score * 100).toFixed(0)}%</td>
            <td>{formatUtc(i.created_at)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function BriefTable({ items }: { items: Brief[] }) {
  if (items.length === 0) return <EmptyState icon="receipt" title="No intelligence briefs generated." />;
  return (
    <table className="data-table" data-testid="brief-table">
      <thead>
        <tr>
          <th>Title</th>
          <th>Type</th>
          <th>Status</th>
          <th>Generated</th>
        </tr>
      </thead>
      <tbody>
        {items.map((b) => (
          <tr key={b.brief_id}>
            <td><strong>{b.title}</strong></td>
            <td><code>{b.brief_type}</code></td>
            <td><StatusBadge value={b.status} /></td>
            <td>{b.generated_at ? formatUtc(b.generated_at) : <span className="muted">—</span>}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function TrendTable({ items }: { items: TrendSignal[] }) {
  if (items.length === 0) return <EmptyState icon="zap" title="No trend signals detected." />;
  return (
    <table className="data-table" data-testid="trend-table">
      <thead>
        <tr>
          <th>Title</th>
          <th>Type</th>
          <th>Confidence</th>
          <th>Urgency</th>
          <th>Status</th>
          <th>Detected</th>
        </tr>
      </thead>
      <tbody>
        {items.map((t) => (
          <tr key={t.signal_id}>
            <td><strong>{t.title}</strong></td>
            <td><code>{t.signal_type}</code></td>
            <td>{(t.confidence * 100).toFixed(0)}%</td>
            <td><StatusBadge value={t.urgency} /></td>
            <td><StatusBadge value={t.status} /></td>
            <td>{formatUtc(t.created_at)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function AddCompetitorForm({ brandId, onDone }: { brandId: string; onDone: () => void }) {
  const [name, setName] = useState("");
  const [category, setCategory] = useState("general");
  const [website, setWebsite] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await sandboxApi.createCompetitor(brandId, {
        name: name.trim(),
        category,
        website_url: website.trim() || undefined,
      }, crypto.randomUUID());
      setName("");
      setWebsite("");
      onDone();
    } catch (err) {
      setError(err instanceof SandboxApiError ? err.message : "Failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className="inline-form" data-testid="add-competitor-form">
      <input type="text" placeholder="Competitor name" value={name} onChange={(e) => setName(e.target.value)} required />
      <select value={category} onChange={(e) => setCategory(e.target.value)}>
        <option value="general">general</option>
        <option value="direct">direct</option>
        <option value="indirect">indirect</option>
        <option value="emerging">emerging</option>
      </select>
      <input type="text" placeholder="Website (optional)" value={website} onChange={(e) => setWebsite(e.target.value)} />
      <button type="submit" className="btn btn-primary" disabled={busy || !name.trim()}>
        {busy ? "Adding…" : "Add Competitor"}
      </button>
      {error && <span className="error">{error}</span>}
    </form>
  );
}

function AddSourceForm({ brandId, onDone }: { brandId: string; onDone: () => void }) {
  const [name, setName] = useState("");
  const [sourceType, setSourceType] = useState("rss_feed");
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await sandboxApi.createSource(brandId, {
        name: name.trim(),
        source_type: sourceType,
        url: url.trim() || undefined,
      }, crypto.randomUUID());
      setName("");
      setUrl("");
      onDone();
    } catch (err) {
      setError(err instanceof SandboxApiError ? err.message : "Failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className="inline-form" data-testid="add-source-form">
      <input type="text" placeholder="Source name" value={name} onChange={(e) => setName(e.target.value)} required />
      <select value={sourceType} onChange={(e) => setSourceType(e.target.value)}>
        {["rss_feed", "api_endpoint", "social_account", "web_page", "document", "manual_entry",
          "competitor_feed", "industry_report", "regulatory_filing", "news_aggregator",
          "podcast", "newsletter", "financial_data", "market_data", "custom"].map((t) => (
          <option key={t} value={t}>{humanize(t)}</option>
        ))}
      </select>
      <input type="text" placeholder="URL (optional)" value={url} onChange={(e) => setUrl(e.target.value)} />
      <button type="submit" className="btn btn-primary" disabled={busy || !name.trim()}>
        {busy ? "Adding…" : "Add Source"}
      </button>
      {error && <span className="error">{error}</span>}
    </form>
  );
}

function GenerateBriefButton({ brandId, onDone }: { brandId: string; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const generate = async () => {
    setBusy(true);
    setError(null);
    try {
      const now = new Date().toISOString().split("T")[0];
      await sandboxApi.generateBrief(brandId, {
        brief_type: "daily",
        title: `Daily Intelligence Brief — ${now}`,
      }, crypto.randomUUID());
      onDone();
    } catch (err) {
      setError(err instanceof SandboxApiError ? err.message : "Failed");
    } finally {
      setBusy(false);
    }
  };
  return (
    <span>
      <button className="btn btn-primary" disabled={busy} onClick={generate} data-testid="generate-brief-btn">
        {busy ? "Generating…" : "Generate Daily Brief"}
      </button>
      {error && <span className="error" style={{ marginLeft: 8 }}>{error}</span>}
    </span>
  );
}

export function IntelligenceView({ mode }: { mode: ApiMode }) {
  const [brandId, setBrandId] = useState("");
  const [tab, setTab] = useState<Tab>("overview");

  const brandsLoader = useCallback(() => sandboxApi.brands(), []);
  const { state: brandsState, retry: retryBrands } = useConsoleResource<BrandList>(mode, brandsLoader, MOCK_WORKFLOW_BRANDS);
  const bid = pickBrand(brandsState.data?.items, brandId);

  const dashLoader = useCallback(() => (bid ? sandboxApi.intelligenceDashboard(bid) : Promise.resolve({} as Record<string, unknown>)), [bid]);
  const { state: dashState, retry: retryDash, refresh: refreshDash } = useSandbox<Record<string, unknown>>(mode, dashLoader);

  const compLoader = useCallback(() => (bid ? sandboxApi.intelligenceCompetitors(bid) : Promise.resolve([])), [bid]);
  const { state: compState, retry: retryComp, refresh: refreshComp } = useSandbox<Record<string, unknown>[]>(mode, compLoader);

  const srcLoader = useCallback(() => (bid ? sandboxApi.intelligenceSources(bid) : Promise.resolve([])), [bid]);
  const { state: srcState, retry: retrySrc, refresh: refreshSrc } = useSandbox<Record<string, unknown>[]>(mode, srcLoader);

  const itemLoader = useCallback(() => (bid ? sandboxApi.intelligenceItems(bid) : Promise.resolve([])), [bid]);
  const { state: itemState, retry: retryItem, refresh: refreshItem } = useSandbox<Record<string, unknown>[]>(mode, itemLoader);

  const briefLoader = useCallback(() => (bid ? sandboxApi.intelligenceBriefs(bid) : Promise.resolve([])), [bid]);
  const { state: briefState, retry: retryBrief, refresh: refreshBrief } = useSandbox<Record<string, unknown>[]>(mode, briefLoader);

  const trendLoader = useCallback(() => (bid ? sandboxApi.intelligenceTrends(bid) : Promise.resolve([])), [bid]);
  const { state: trendState, retry: retryTrend } = useSandbox<Record<string, unknown>[]>(mode, trendLoader);

  const retryAll = useRetryAll(retryBrands, retryDash, retryComp, retrySrc, retryItem, retryBrief, retryTrend);
  const refreshAll = useCallback(() => { refreshDash(); refreshComp(); refreshSrc(); refreshItem(); refreshBrief(); }, [refreshDash, refreshComp, refreshSrc, refreshItem, refreshBrief]);

  if (brandsState.status === "error") return <><Header /><ConnectionError error={brandsState.error!} onRetry={retryAll} /></>;
  if (brandsState.status === "loading" || !brandsState.data) return <><Header /><LoadingState label="Loading intelligence data" /></>;

  const dash = dashState.data as Dashboard | null;
  const competitors = (compState.data ?? []) as unknown as Competitor[];
  const sources = (srcState.data ?? []) as unknown as Source[];
  const items = (itemState.data ?? []) as unknown as ResearchItem[];
  const briefs = (briefState.data ?? []) as unknown as Brief[];
  const trends = (trendState.data ?? []) as unknown as TrendSignal[];

  const tabs: { id: Tab; label: string; count: number }[] = [
    { id: "overview", label: "Overview", count: 0 },
    { id: "competitors", label: "Competitors", count: competitors.length },
    { id: "sources", label: "Sources", count: sources.length },
    { id: "items", label: "Research Items", count: items.length },
    { id: "briefs", label: "Briefs", count: briefs.length },
    { id: "trends", label: "Trends", count: trends.length },
  ];

  return (
    <>
      <Header
        actions={
          <button className="btn" onClick={refreshAll} data-testid="refresh-btn">
            <Icon name="refresh" /> Refresh
          </button>
        }
      />

      <div className="toolbar" data-testid="intelligence-toolbar">
        <BrandSelect id="intel-brand" brands={brandsState.data.items} value={bid} onChange={(v) => { setBrandId(v); }} />
      </div>

      <div className="tab-bar" data-testid="intelligence-tabs">
        {tabs.map((t) => (
          <button
            key={t.id}
            className={`tab ${tab === t.id ? "active" : ""}`}
            onClick={() => setTab(t.id)}
            data-testid={`tab-${t.id}`}
          >
            {t.label}
            {t.count > 0 && <span className="badge">{t.count}</span>}
          </button>
        ))}
      </div>

      {dashState.status === "error" && <ConnectionError error={dashState.error!} onRetry={retryAll} />}

      {tab === "overview" && dash && <DashboardKpis d={dash} />}

      {tab === "competitors" && (
        <section className="card" data-testid="competitors-section">
          <div className="card-head">
            <h3><Icon name="users" /> Competitors</h3>
          </div>
          <AddCompetitorForm brandId={bid} onDone={refreshAll} />
          {compState.status === "loading" ? <LoadingState label="Loading competitors" /> : <CompetitorTable items={competitors} />}
        </section>
      )}

      {tab === "sources" && (
        <section className="card" data-testid="sources-section">
          <div className="card-head">
            <h3><Icon name="database" /> Research Sources</h3>
          </div>
          <AddSourceForm brandId={bid} onDone={refreshAll} />
          {srcState.status === "loading" ? <LoadingState label="Loading sources" /> : <SourceTable items={sources} />}
        </section>
      )}

      {tab === "items" && (
        <section className="card" data-testid="items-section">
          <div className="card-head">
            <h3><Icon name="file" /> Research Items</h3>
          </div>
          {itemState.status === "loading" ? <LoadingState label="Loading items" /> : <ItemTable items={items} />}
        </section>
      )}

      {tab === "briefs" && (
        <section className="card" data-testid="briefs-section">
          <div className="card-head">
            <h3><Icon name="receipt" /> Intelligence Briefs</h3>
            <GenerateBriefButton brandId={bid} onDone={refreshAll} />
          </div>
          {briefState.status === "loading" ? <LoadingState label="Loading briefs" /> : <BriefTable items={briefs} />}
        </section>
      )}

      {tab === "trends" && (
        <section className="card" data-testid="trends-section">
          <div className="card-head">
            <h3><Icon name="zap" /> Trend Signals</h3>
          </div>
          {trendState.status === "loading" ? <LoadingState label="Loading trends" /> : <TrendTable items={trends} />}
        </section>
      )}
    </>
  );
}
