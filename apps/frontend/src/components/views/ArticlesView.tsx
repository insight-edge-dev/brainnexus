"use client";

import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import type { ArticleCreate, ArticleList, ArticleResult, ArticleRulesOut, BrandList } from "../../contracts/generated";
import { MOCK_WORKFLOW_BRANDS } from "../../mock/workflows";
import { MOCK_ARTICLES, MOCK_ARTICLE_RULES } from "../../mock/operations";
import { sandboxApi } from "../../lib/sandbox-client";
import { useRetryAll } from "../../lib/use-sandbox";
import { pickBrand, useConsoleResource } from "../../lib/use-workflow";
import { platformName } from "../../lib/command";
import { createHref } from "../../lib/create-content";
import { humanize } from "../../lib/format";
import { OwnRecordsOnly } from "../ClientReadGate";
import { ConnectionError } from "../ConnectionError";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, LoadingState, Notice, PageHeader } from "../ui/primitives";
import { ItemList, OfflineSampleNotice, RunCard } from "../ui/workflow";
import { VariantField, VariantOutcome, useVariant } from "../forms/VariantField";
import { BrandSelect, FormErrors, PATTERNS, SubmissionOutcome, errText, lenErr, newKey, useActor } from "../forms/shared";

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="Operations"
      title="Articles & Knowledge Hub"
      subtitle="Turn approved knowledge of the brand into an article: each sentence keeps its source, facts are checked, and title and description come from the checked text. A second person approves the article. Nothing is published from here."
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

function ArticleDetail({ a }: { a: ArticleResult }) {
  return (
    <RunCard
      run={{ ...a, approval_id: a.approval_id ?? null }}
      testId="w11-run"
      title={<>{a.title ?? "Article specification"} <SyntheticLabel /></>}
      approvalWhat="whether this article package is accepted (the website destination stays disabled)"
      stepsFallback={<p className="muted">Below are the brief, the draft, the checks and where the article goes.</p>}
    >
      <dl className="kv">
        <dt>Purpose</dt>
        <dd>{a.purpose ?? "—"}</dd>
        <dt>Opening</dt>
        <dd data-testid="w11-opening">{a.opening ?? "—"}</dd>
        <dt>End</dt>
        <dd data-testid="w11-closing">{a.closing || "—"}</dd>
        <dt>Fact-check</dt>
        <dd data-testid="w11-factcheck">{humanize(a.factcheck_decision) || "not reached"}</dd>
        <dt>Title and description for search</dt>
        <dd>
          {a.meta_title ?? "—"}
          {a.meta_description ? ` · ${a.meta_description}` : ""}
        </dd>
        <dt>Address of the page</dt>
        <dd>
          {a.slug ?? "—"} · {a.canonical_path ?? "—"}
        </dd>
        <dt>Found by search engines</dt>
        <dd data-testid="w11-indexing">
          {humanize(a.indexing)} / {humanize(a.ranking)} · website publishing {a.website_publishing_enabled ? "enabled" : "disabled"}
        </dd>
        <dt>Approval needed</dt>
        <dd>{a.approval_level ? `${a.approval_level} (${a.approver_role ?? "approver"})` : "—"}</dd>
      </dl>
      {(a.sections ?? []).length > 0 && (
        <div className="stack" data-testid="w11-sections">
          <h3>Sections (each sentence lists the approved items it restates)</h3>
          {(a.sections ?? []).map((s) => (
            <div key={s.section_id} className="stack">
              <strong>{s.heading}</strong>
              <ItemList none="No sentences." items={(s.sentences ?? []).map((x) => `${x.text} [${x.support.join(", ") || "no support"}]`)} />
            </div>
          ))}
        </div>
      )}
      <div className="grid grid-2">
        <div className="stack">
          <h3>Technical checks</h3>
          <ItemList testId="w11-checks" none="None ran." items={(a.technical_checks ?? []).map((c) => `${c.status} ${humanize(c.check)} (${c.capability_id}): ${c.detail}`)} />
        </div>
        <div className="stack">
          <h3>Evidence gaps, quarantined notes and findings</h3>
          <ItemList
            none="None."
            items={[
              ...(a.evidence_gaps ?? []).map((x) => `gap: ${x}`),
              ...(a.quarantined_notes ?? []).map((x) => `quarantined: ${x}`),
              ...(a.findings ?? []).map((f) => Object.values(f).join(" · ")),
              ...(a.rejected_refs ?? []).map((f) => `rejected: ${Object.values(f).join(" · ")}`),
            ]}
          />
        </div>
        <div className="stack">
          <h3>Announcements proposed for channels (not sent)</h3>
          <ItemList
            none="None proposed."
            items={[...(a.distribution ?? []).map(teaserText), ...(a.distribution_rejected ?? []).map((d) => `Not for ${platformName(d.platform ?? "this channel")}: ${d.reason ?? "no reason is recorded"}`)]}
          />
        </div>
      </div>
    </RunCard>
  );
}

/** An announcement of the article for one channel: a proposal that needs a text and an approval of its own. */
const teaserText = (d: Record<string, unknown>) => `${platformName(String(d.platform ?? "channel"))}: “${String(d.text ?? "no text")}” It needs its own check and approval before it can be sent.`;

/** Mission 43: specific results an article request can ask for (its `variant`). */
const W11_VARIANTS = ["article_keyword_metadata", "glossary", "claim_ledger"] as const;

function splitList(v: string): string[] {
  return v
    .split(/[\n,]/)
    .map((x) => x.trim())
    .filter(Boolean);
}

function ArticleForm({ brandId, offline, rules, actorId, onDone }: { brandId: string; offline: boolean; rules: ArticleRulesOut; actorId: string | null; onDone: () => void }) {
  const id = useId();
  const variant = useVariant(W11_VARIANTS);
  const [title, setTitle] = useState("");
  const [purpose, setPurpose] = useState("");
  const [kind, setKind] = useState<NonNullable<ArticleCreate["resource_kind"]>>("evergreen");
  const [audience, setAudience] = useState("");
  const [keyword, setKeyword] = useState("");
  const [secondary, setSecondary] = useState("");
  const [sections, setSections] = useState("");
  const [refs, setRefs] = useState("");
  const [slug, setSlug] = useState("");
  const [schema, setSchema] = useState<NonNullable<ArticleCreate["structured_data_type"]>>("Article");
  const [platforms, setPlatforms] = useState<("whatsapp" | "youtube")[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ArticleResult | null>(null);
  const [asked, setAsked] = useState<string | null>(null);

  const sec = splitList(secondary);
  const secs = splitList(sections);
  const kref = splitList(refs);
  const errors: string[] = [];
  if (!brandId) errors.push("Choose a brand first");
  for (const e of [lenErr("Title", title, 5, 120), lenErr("Purpose", purpose, 10, 400), lenErr("Audience", audience, 3, 200), lenErr("Primary keyword", keyword, 2, 60)]) if (e) errors.push(e);
  if (sec.length > 5) errors.push("Secondary keywords: at most 5");
  if (secs.length > 6) errors.push("Sections: at most 6");
  if (kref.length > 12) errors.push("Knowledge references: at most 12");
  if (slug && (slug.length < 3 || slug.length > 80 || !PATTERNS.slug.test(slug))) errors.push("Slug: 3–80 lowercase letters, digits and hyphens");
  const ready = !offline && errors.length === 0;

  async function submit() {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const body: ArticleCreate = {
        brand_id: brandId,
        title: title.trim(),
        purpose: purpose.trim(),
        resource_kind: kind,
        audience: audience.trim(),
        primary_keyword: keyword.trim(),
        secondary_keywords: sec,
        sections: secs,
        knowledge_refs: kref,
        research_notes: [],
        slug: slug || null,
        structured_data_type: schema,
        distribution_platforms: platforms,
        ...(variant.value ? { variant: variant.value as ArticleCreate["variant"] } : {}),
      };
      setResult(await sandboxApi.createArticle(body, newKey()));
      setAsked(body.variant ?? null);
      onDone();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  const dis = busy || offline;
  return (
    <section className="card" data-testid="w11-form">
      <div className="card-head">
        <div>
          <h2>Request an article specification</h2>
          <p>
            Needs at least {rules.min_knowledge_items} approved knowledge items, {rules.min_sections} sections and {rules.min_words} words; a purpose too close to existing content (≥{" "}
            {rules.duplicate_purpose_threshold}) is held. Website scope: {humanize(rules.website_scope)}.
          </p>
        </div>
      </div>
      <div className="card-body stack">
        {offline && <Notice tone="warn">This is not possible in the offline demonstration.</Notice>}
        <div className="form-grid">
          <div className="field">
            <label htmlFor={`${id}-title`}>Title</label>
            <input id={`${id}-title`} className="input" maxLength={120} value={title} disabled={dis} onChange={(e) => setTitle(e.target.value)} data-testid="w11-title" />
          </div>
          <div className="field">
            <label htmlFor={`${id}-kw`}>Primary keyword</label>
            <input id={`${id}-kw`} className="input" maxLength={60} value={keyword} disabled={dis} onChange={(e) => setKeyword(e.target.value)} data-testid="w11-keyword" />
          </div>
          <div className="field span-2">
            <label htmlFor={`${id}-purpose`}>Purpose (distinct from existing content)</label>
            <input id={`${id}-purpose`} className="input" maxLength={400} value={purpose} disabled={dis} onChange={(e) => setPurpose(e.target.value)} data-testid="w11-purpose" />
          </div>
          <div className="field">
            <label htmlFor={`${id}-aud`}>Audience</label>
            <input id={`${id}-aud`} className="input" maxLength={200} value={audience} disabled={dis} onChange={(e) => setAudience(e.target.value)} data-testid="w11-audience" />
          </div>
          <VariantField id={`${id}-variant`} options={W11_VARIANTS} choice={variant} testId="w11-variant" disabled={dis} />
          <div className="field">
            <label htmlFor={`${id}-kind`}>Resource kind</label>
            <select id={`${id}-kind`} className="select" value={kind} disabled={dis} onChange={(e) => setKind(e.target.value as typeof kind)}>
              <option value="evergreen">Evergreen</option>
              <option value="current">Current</option>
              <option value="original">Original</option>
            </select>
          </div>
          <div className="field">
            <label htmlFor={`${id}-sec`}>Secondary keywords (comma separated, up to 5)</label>
            <input id={`${id}-sec`} className="input" value={secondary} disabled={dis} onChange={(e) => setSecondary(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor={`${id}-secs`}>Section headings (comma separated, up to 6; optional)</label>
            <input id={`${id}-secs`} className="input" value={sections} disabled={dis} onChange={(e) => setSections(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor={`${id}-refs`}>Approved knowledge item IDs (comma separated; optional)</label>
            <input id={`${id}-refs`} className="input" value={refs} disabled={dis} onChange={(e) => setRefs(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor={`${id}-slug`}>Slug (optional)</label>
            <input id={`${id}-slug`} className="input" maxLength={80} value={slug} disabled={dis} onChange={(e) => setSlug(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor={`${id}-schema`}>Structured data type</label>
            <select id={`${id}-schema`} className="select" value={schema} disabled={dis} onChange={(e) => setSchema(e.target.value as typeof schema)}>
              <option value="Article">Article</option>
              <option value="FAQPage">FAQ page</option>
              <option value="none">None</option>
            </select>
          </div>
          <fieldset className="field" disabled={dis}>
            <legend>Distribution teasers (proposals only)</legend>
            <div className="chip-row">
              {(["whatsapp", "youtube"] as const).map((p) => (
                <label key={p} className="check-row">
                  <input type="checkbox" checked={platforms.includes(p)} onChange={(e) => setPlatforms((cur) => (e.target.checked ? [...cur, p] : cur.filter((x) => x !== p)))} />
                  {p === "whatsapp" ? "WhatsApp" : "YouTube"}
                </label>
              ))}
            </div>
          </fieldset>
        </div>
        {!offline && <FormErrors errors={errors} testId="w11-form-errors" />}
        <div className="btn-row">
          <button type="button" className="btn btn-primary" onClick={submit} disabled={busy || !ready} data-testid="w11-submit">
            <Icon name="file" size={14} /> {busy ? "Running article workflow…" : "Write the article"}
          </button>
        </div>
        {error && <Notice tone="bad">{error}</Notice>}
        {result && (
          <SubmissionOutcome run={result} actorId={actorId} testId="w11-result" what="whether this article package is accepted">
            {result.hold_code ? <p className="muted">Hold code: {humanize(result.hold_code)}.</p> : null}
            <VariantOutcome variant={asked} executionId={result.execution_id} />
          </SubmissionOutcome>
        )}
      </div>
    </section>
  );
}

export function ArticlesView({ mode }: { mode: ApiMode }) {
  const offline = mode === "offline-demo";
  const actorId = useActor(mode);
  const brands = useConsoleResource<BrandList>(mode, sandboxApi.brands, MOCK_WORKFLOW_BRANDS);
  const rules = useConsoleResource<ArticleRulesOut>(mode, sandboxApi.articleRules, MOCK_ARTICLE_RULES);
  const [chosen, setChosen] = useState("");
  const brand = pickBrand(brands.state.data?.items, chosen);
  const load = useCallback(() => (brand ? sandboxApi.articles(brand) : Promise.resolve<ArticleList>({ items: [], next_cursor: null, synthetic: true })), [brand]);
  const runs = useConsoleResource<ArticleList>(mode, load, MOCK_ARTICLES);
  const retryAll = useRetryAll(brands.retry, rules.retry, runs.retry);
  const failed = [brands, rules, runs].find((x) => x.state.status === "error");
  if (failed?.state.error) {
    return (
      <>
        <Header />
        <ConnectionError error={failed.state.error} onRetry={retryAll} />
      </>
    );
  }
  if (!brands.state.data || !rules.state.data || !runs.state.data) {
    return (
      <>
        <Header />
        <LoadingState label="Loading articles…" rows={3} />
      </>
    );
  }
  const r = rules.state.data;
  const items = runs.state.data.items;
  return (
    <>
      <Header onRefresh={offline ? undefined : runs.refresh} />
      <div className="stack">
        {offline && <OfflineSampleNotice what="article runs" />}
        <BrandSelect id="w11-brand" brands={brands.state.data.items} value={brand} onChange={setChosen} />
        <section className="card" data-testid="w11-rules">
          <div className="card-head">
            <div>
              <h2>
                What an article has to pass <SyntheticLabel />
              </h2>
              <p>{r.note}</p>
            </div>
            <span className="badge badge-hold">Website publishing disabled</span>
          </div>
          <div className="card-body stack">
            <ItemList none="No gates." items={r.gates} />
            <ItemList testId="w11-not-run" none="None." items={r.not_run_checks.map((c) => `${c.status} ${humanize(c.check)} (${c.capability_id}): ${c.detail}`)} />
          </div>
        </section>
        <p className="small" style={{ margin: 0 }} data-testid="w11-by-ai">
          This page builds an article from the exact sentences of approved knowledge. <Link href={createHref("article", "", null, null)}>Have an article written by AI</Link> instead: you read and approve it on its own page. Its plan is listed here as well, with sample words.
        </p>
        <OwnRecordsOnly><ArticleForm brandId={brand} offline={offline} rules={r} actorId={actorId} onDone={runs.refresh} /></OwnRecordsOnly>
        {items.length === 0 ? (
          <EmptyState icon="file" title="No article runs yet" testId="w11-empty">
            Request one above. Thin knowledge, a duplicate purpose or an unsupported claim holds the run before any approval is created.
          </EmptyState>
        ) : (
          items.map((a) => <ArticleDetail key={a.execution_id} a={a} />)
        )}
      </div>
    </>
  );
}
