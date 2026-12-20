"use client";

/**
 * /memory: brand memory and knowledge, read-only.
 *
 * - Brand summary from GET /sandbox/v1/brands (memory_item_count, voice_summary).
 * - Lane H memory views (GET /sandbox/v1/memory/search|feedback|learning|proposals|jobs): ranked items with provenance
 *   and verification, feedback, per-topic learning, never-applied proposals and embedding jobs. Each section loads on
 *   its own: a plain 404/405 shows "not available in this build", a 403 shows "not permitted for this principal"
 *   (memory needs a brand-scoped internal principal; cross-brand access is denied by the backend).
 * - Trust: an item is VERIFIED only when the backend says so and its approval_state is APPROVED; model-origin output
 *   is never presented as verified financial knowledge. Real embeddings are DISABLED (local synthetic embedder).
 * Nothing here writes, reviews, revokes, embeds or applies anything.
 */
import Link from "next/link";
import { useCallback, useId, useState, type ReactNode } from "react";
import type { ApiMode } from "../../lib/mode";
import type { BrandList } from "../../contracts/generated";
import {
  MEMORY_DOMAINS,
  type MemoryDomain,
  type MemoryFeedbackItem,
  type MemoryJobItem,
  type MemoryLearningItem,
  type MemoryList,
  type MemoryProposalItem,
  type MemorySearchItem,
} from "../../contracts/pending";
import { memoryApi, memoryTrust, searchErrors, type MemorySearchQuery } from "../../lib/memory-client";
import type { Optional } from "../../lib/optional";
import { sandboxApi } from "../../lib/sandbox-client";
import { pickBrand, useConsoleResource } from "../../lib/use-workflow";
import { formatInt, formatUtc, humanize, shortId } from "../../lib/format";
import { MOCK_MEMORY_FEEDBACK, MOCK_MEMORY_JOBS, MOCK_MEMORY_LEARNING, MOCK_MEMORY_PROPOSALS, MOCK_MEMORY_SEARCH } from "../../mock/memory";
import { MOCK_WORKFLOW_BRANDS } from "../../mock/workflows";
import { BrandSelect, errText, FormErrors } from "../forms/shared";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, Notice, PageHeader } from "../ui/primitives";
import { ApiUnavailable, ResourceGate, SectionState } from "../ui/resource";
import { OfflineSampleNotice } from "../ui/workflow";

const C = {
  search: "GET /sandbox/v1/memory/search?q&k&domain&verified_only",
  feedback: "GET /sandbox/v1/memory/feedback?topic",
  learning: "GET /sandbox/v1/memory/learning",
  proposals: "GET /sandbox/v1/memory/proposals",
  jobs: "GET /sandbox/v1/memory/jobs",
};

function ok<T>(data: T): Optional<T> {
  return { available: true, data };
}
const NONE: Optional<never> = { available: false, reason: "no brand in scope" };

function Header() {
  return (
    <PageHeader
      eyebrow="Operations · Knowledge"
      title="Brand Memory"
      subtitle="Per-brand memory with provenance and verification, as the backend reports it. Memory is isolated per brand (cross-brand sharing disabled), untrusted input stays quarantined, and model output stays UNVERIFIED until an independent human approves it."
    />
  );
}

function TrustBadges({ i }: { i: MemorySearchItem }) {
  const t = memoryTrust(i);
  return (
    <span className="chip-row" data-testid="memory-trust" data-verification={t.verification} data-financial-verified={String(t.financialVerified)} data-model-origin={String(t.modelOrigin)}>
      <span className={`badge ${t.verification === "VERIFIED" ? "badge-ok" : "badge-warn"}`}>{t.verification}</span>
      {t.modelOrigin ? <span className="badge badge-info">Model output</span> : null}
      {i.domain === "financial" ? (
        <span className={`badge ${t.financialVerified ? "badge-ok" : "badge-warn"}`}>{t.financialVerified ? "Verified financial knowledge" : "Not verified financial knowledge"}</span>
      ) : null}
    </span>
  );
}

function SearchResults({ l }: { l: MemoryList<MemorySearchItem> }) {
  if (l.items.length === 0)
    return (
      <EmptyState icon="search" title="No matching memory" testId="memory-search-empty">
        Nothing in this brand&apos;s memory matched.
      </EmptyState>
    );
  return (
    <ol className="stack" style={{ margin: 0, paddingLeft: "1.1rem" }} data-testid="memory-results">
      {l.items.map((i) => (
        <li key={i.chunk_id} data-testid="memory-result" data-chunk={i.chunk_id}>
          <div className="stack">
            <div>
              <TrustBadges i={i} /> <span className="muted small">score {i.score} · {humanize(i.domain)}</span> {i.synthetic ? <SyntheticLabel /> : null}
            </div>
            <p style={{ margin: 0 }}>{i.content}</p>
            <p className="muted small" data-testid="memory-provenance" style={{ margin: 0 }}>
              Source {humanize(i.provenance.source_kind)} <code>{i.provenance.source_ref}</code> · origin {i.provenance.origin}
              {i.provenance.model_id ? ` (${i.provenance.model_id})` : ""} · approval {humanize(i.provenance.approval_state)} · by {i.provenance.actor_id ?? "unknown"} ·{" "}
              {formatUtc(i.provenance.created_at)}
              {i.provenance.expires_at ? ` · expires ${formatUtc(i.provenance.expires_at)}` : ""}
            </p>
          </div>
        </li>
      ))}
    </ol>
  );
}

function Search({ brand, offline }: { brand: string; offline: boolean }) {
  const id = useId();
  const [q, setQ] = useState("");
  const [k, setK] = useState("5");
  const [domain, setDomain] = useState<MemoryDomain | "">("");
  const [verifiedOnly, setVerifiedOnly] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [res, setRes] = useState<Optional<MemoryList<MemorySearchItem>> | null>(offline ? ok(MOCK_MEMORY_SEARCH) : null);
  const query: MemorySearchQuery = { q, k: Number(k), domain, verified_only: verifiedOnly };
  const errors = brand ? searchErrors(query) : ["No brand in scope"];
  async function run() {
    setBusy(true);
    setError(null);
    try {
      setRes(await memoryApi.search(brand, query));
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  const dis = offline || busy;
  const forbidden = error?.includes("(FORBIDDEN)") ?? false;
  return (
    <section className="card" data-testid="memory-search">
      <div className="card-head">
        <div>
          <h2>
            Search brand memory <SyntheticLabel />
          </h2>
          <p>Ranked by the backend under the authenticated brand scope. The query is embedded locally by a synthetic embedder; no provider is called.</p>
        </div>
      </div>
      <div className="card-body stack">
        {offline && <Notice tone="warn">Offline Demo Mode: search is disabled; the results below are bundled synthetic samples.</Notice>}
        <div className="form-grid">
          <div className="field span-2">
            <label htmlFor={`${id}-q`}>Query</label>
            <input id={`${id}-q`} className="input" maxLength={500} value={q} disabled={dis} onChange={(e) => setQ(e.target.value)} data-testid="memory-q" />
          </div>
          <div className="field">
            <label htmlFor={`${id}-k`}>Results (1–50)</label>
            <input id={`${id}-k`} className="input" inputMode="numeric" value={k} disabled={dis} onChange={(e) => setK(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor={`${id}-d`}>Domain</label>
            <select id={`${id}-d`} className="select" value={domain} disabled={dis} onChange={(e) => setDomain(e.target.value as MemoryDomain | "")}>
              <option value="">Any</option>
              {MEMORY_DOMAINS.map((d) => (
                <option key={d} value={d}>
                  {humanize(d)}
                </option>
              ))}
            </select>
          </div>
          <label className="check-row">
            <input type="checkbox" checked={verifiedOnly} disabled={dis} onChange={(e) => setVerifiedOnly(e.target.checked)} />
            Human-verified items only
          </label>
        </div>
        {!offline && q !== "" && <FormErrors errors={errors} testId="memory-search-errors" />}
        <div className="btn-row">
          <button type="button" className="btn btn-primary" onClick={run} disabled={dis || errors.length > 0} data-testid="memory-search-submit">
            <Icon name="search" size={14} /> {busy ? "Searching…" : "Search"}
          </button>
        </div>
        {error && (
          <Notice tone={forbidden ? "warn" : "bad"}>
            {forbidden ? "Not permitted for this principal: " : "Search failed: "}
            {error}
          </Notice>
        )}
        {res ? res.available ? <SearchResults l={res.data} /> : <ApiUnavailable what="Memory search" reason={res.reason} contract={C.search} testId="memory-search-unavailable" /> : null}
      </div>
    </section>
  );
}

function Table({ caption, heads, rows, testId }: { caption: string; heads: string[]; rows: ReactNode[][]; testId: string }) {
  return (
    <div className="table-wrap">
      <table data-testid={testId}>
        <caption>{caption}</caption>
        <thead>
          <tr>
            {heads.map((h) => (
              <th key={h} scope="col">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} data-testid={`${testId}-row`}>
              {r.map((c, j) => (
                <td key={j}>{c}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Card({ title, sub, children, testId }: { title: string; sub: string; children: ReactNode; testId: string }) {
  return (
    <section className="card" data-testid={testId}>
      <div className="card-head">
        <div>
          <h2>
            {title} <SyntheticLabel />
          </h2>
          <p>{sub}</p>
        </div>
      </div>
      <div className="card-body">{children}</div>
    </section>
  );
}

const none = (what: string) => <p className="muted">No {what} recorded for this brand.</p>;

export function MemoryView({ mode }: { mode: ApiMode }) {
  const offline = mode === "offline-demo";
  const brands = useConsoleResource<BrandList>(mode, sandboxApi.brands, MOCK_WORKFLOW_BRANDS);
  const [chosen, setChosen] = useState("");
  const brand = pickBrand(brands.state.data?.items, chosen);
  const loadFb = useCallback(() => (brand ? memoryApi.feedback(brand) : Promise.resolve(NONE)), [brand]);
  const loadLr = useCallback(() => (brand ? memoryApi.learning(brand) : Promise.resolve(NONE)), [brand]);
  const loadPr = useCallback(() => (brand ? memoryApi.proposals(brand) : Promise.resolve(NONE)), [brand]);
  const loadJb = useCallback(() => (brand ? memoryApi.jobs(brand) : Promise.resolve(NONE)), [brand]);
  const fb = useConsoleResource<Optional<MemoryList<MemoryFeedbackItem>>>(mode, loadFb, SAMPLES.fb);
  const lr = useConsoleResource<Optional<MemoryList<MemoryLearningItem>>>(mode, loadLr, SAMPLES.lr);
  const pr = useConsoleResource<Optional<MemoryList<MemoryProposalItem>>>(mode, loadPr, SAMPLES.pr);
  const jb = useConsoleResource<Optional<MemoryList<MemoryJobItem>>>(mode, loadJb, SAMPLES.jb);
  const loaded = [fb.state.data, lr.state.data, pr.state.data, jb.state.data].find((d) => d?.available);
  const meta = loaded && loaded.available ? loaded.data : null;
  return (
    <ResourceGate resources={[brands]} header={<Header />} loadingLabel="Loading brand memory…" rows={1}>
      {() => {
        const items = (brands.state.data as BrandList).items;
        return (
          <>
            <Header />
            <div className="stack" data-testid="memory">
              {offline && <OfflineSampleNotice what="brand memory records" />}
              <BrandSelect id="memory-brand" brands={items} value={brand} onChange={setChosen} />
              <div className={`notice ${meta?.real_embeddings === "ENABLED" ? "bad" : "ok"}`} data-testid="memory-real-embeddings" data-state={meta?.real_embeddings ?? "UNKNOWN"}>
                <Icon name="lock" size={16} />
                <div>
                  Real embedding requests: <strong>{meta?.real_embeddings ?? "Unknown"}</strong>
                  {meta ? (
                    <>
                      {" "}· embedder <code>{meta.embedder_id}</code>
                    </>
                  ) : null}
                  . This page never calls a provider.
                </div>
              </div>
              <section className="card" data-testid="memory-brands">
                <div className="card-head">
                  <div>
                    <h2>
                      Brands in scope <SyntheticLabel />
                    </h2>
                    <p>Memory item count and voice summary from GET /sandbox/v1/brands.</p>
                  </div>
                </div>
                <div className="card-body">
                  {items.length === 0 ? (
                    <EmptyState icon="brand" title="No brand in scope" testId="memory-empty">
                      The principal has no brand in scope, so no memory can be read.
                    </EmptyState>
                  ) : (
                    <Table
                      caption="Brand memory summary (read-only)"
                      testId="memory-brand-table"
                      heads={["Brand", "Memory items", "Voice summary"]}
                      rows={items.map((b) => [
                        <span key="n" data-testid="memory-brand" data-brand={b.brand_id}>
                          {b.name} <code>{b.brand_id}</code>
                        </span>,
                        <span key="c" data-testid="memory-count">
                          {typeof b.memory_item_count === "number" ? formatInt(b.memory_item_count) : "Unknown"}
                        </span>,
                        b.voice_summary || "None recorded",
                      ])}
                    />
                  )}
                </div>
              </section>
              {brand ? (
                <>
                  <Search key={brand} brand={brand} offline={offline} />
                  <Card title="Learning by topic" sub="Per-topic history from human/system feedback (model-origin feedback is not learned from)." testId="memory-learning">
                    <SectionState state={lr.state} retry={lr.retry} what="Memory learning" contract={C.learning} testId="memory-learning-state">
                      {(l) =>
                        l.items.length === 0 ? none("learning") : <Table caption="Learning summary" testId="memory-learning-table" heads={["Topic", "Events", "Mean score", "Positive", "Negative"]} rows={l.items.map((x) => [x.topic, x.events, x.mean_score ?? "Unknown", x.positive, x.negative])} />
                      }
                    </SectionState>
                  </Card>
                  <Card title="Feedback" sub="Feedback signals recorded for this brand." testId="memory-feedback">
                    <SectionState state={fb.state} retry={fb.retry} what="Memory feedback" contract={C.feedback} testId="memory-feedback-state">
                      {(l) =>
                        l.items.length === 0 ? none("feedback") : <Table caption="Feedback" testId="memory-feedback-table" heads={["Signal", "Score", "Topic", "Origin", "Actor", "Recorded"]} rows={l.items.map((x) => [humanize(x.signal), x.score ?? "Unknown", x.topic ?? "None", x.origin, x.actor_id ?? "Unknown", formatUtc(x.created_at)])} />
                      }
                    </SectionState>
                  </Card>
                  <Card title="Optimization proposals" sub="Derived proposals for a human; never auto-applied." testId="memory-proposals">
                    <SectionState state={pr.state} retry={pr.retry} what="Memory proposals" contract={C.proposals} testId="memory-proposals-state">
                      {(l) =>
                        l.items.length === 0 ? none("proposals") : <Table caption="Proposals" testId="memory-proposals-table" heads={["Title", "Kind", "Status", "Auto-apply", "Rationale"]} rows={l.items.map((x) => [x.title, humanize(x.kind), humanize(x.status), x.auto_apply ? "Yes" : "No", x.rationale])} />
                      }
                    </SectionState>
                  </Card>
                  <Card title="Embedding jobs" sub="Local synthetic embedding jobs per memory chunk." testId="memory-jobs">
                    <SectionState state={jb.state} retry={jb.retry} what="Memory embedding jobs" contract={C.jobs} testId="memory-jobs-state">
                      {(l) =>
                        l.items.length === 0 ? none("embedding jobs") : <Table caption="Embedding jobs" testId="memory-jobs-table" heads={["Job", "Chunk", "Embedder", "State", "Reason"]} rows={l.items.map((x) => [<code key="j">{shortId(x.job_id)}</code>, <code key="c">{shortId(x.chunk_id)}</code>, x.embedder_id, humanize(x.state), x.reason ?? "None"])} />
                      }
                    </SectionState>
                  </Card>
                </>
              ) : null}
              <Notice tone="info">
                Research and signals: <Link href="/research">Research &amp; Signals</Link>. Articles and knowledge rules: <Link href="/articles">Articles &amp; Knowledge</Link>.
              </Notice>
            </div>
          </>
        );
      }}
    </ResourceGate>
  );
}

const SAMPLES = {
  fb: ok(MOCK_MEMORY_FEEDBACK),
  lr: ok(MOCK_MEMORY_LEARNING),
  pr: ok(MOCK_MEMORY_PROPOSALS),
  jb: ok(MOCK_MEMORY_JOBS),
};
