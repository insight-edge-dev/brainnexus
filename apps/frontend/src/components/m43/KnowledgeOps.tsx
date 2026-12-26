"use client";

/**
 * Mission 43 (operator-approved beyond RC4; sandbox, pre-T00): the "Review & health" and "Insights" sections of
 * /intelligence/knowledge, and the document import of a source row. Quarantined text is shown as data to a human
 * reviewer: it is rendered as plain text, never retrieved and never followed.
 */
import { useCallback, useId, useState } from "react";
import type { KnowledgeInsights, KnowledgeRunOut, QuarantineItem, QuarantineList, SourceHealthList } from "../../contracts/generated";
import { ldKey } from "../../lib/category-intel";
import { formatUtc, humanize } from "../../lib/format";
import { freshnessText, freshnessTone } from "../../lib/intelligence";
import { IMPORT_EXTENSIONS, competitorRows, importFileError, insightsApi, insufficientHistory, knowledgeOpsApi, opportunityRows, scoreText, toBase64, trendRows, type OpsLevel } from "../../lib/m43-ops";
import type { ApiMode } from "../../lib/mode";
import { countText } from "../../lib/reported";
import { useSandbox } from "../../lib/use-sandbox";
import { LdStatus, SyntheticMark, ToneBadge } from "../m41ld/common";
import { RoleNote, useAction } from "../m37/common";
import { EmptyState } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";

export function QuarantinePanel({ mode, level, tenantKey, blocked }: { mode: ApiMode; level: OpsLevel; tenantKey: string; blocked: string | null }) {
  const load = useCallback(() => knowledgeOpsApi(level, tenantKey).quarantine(), [level, tenantKey]);
  const list = useSandbox<QuarantineList>(mode, load);
  const a = useAction();
  return (
    <section className="card" aria-labelledby={`q-h-${level}`} data-testid="quarantine-panel">
      <div className="card-head">
        <div>
          <h2 id={`q-h-${level}`}>Quarantine review</h2>
          <p className="small muted">Collected text that reads like instructions. It is kept as data: never retrieved, never followed. A person confirms it, or releases a cleaned copy that still needs independent review.</p>
        </div>
      </div>
      <div className="card-body stack">
        <RoleNote reason={blocked} />
        <LdStatus a={a} testId="quarantine" />
        <ResourceGate resources={[list]} header={null} loadingLabel="Loading the quarantine…" rows={1}>
          {() => {
            const d = list.state.data as QuarantineList;
            return d.items.length === 0 ? (
              <EmptyState icon="shield" title="Nothing waits in quarantine." testId="quarantine-empty" />
            ) : (
              <ul className="stack" style={{ listStyle: "none", margin: 0, padding: 0 }}>
                {d.items.map((i) => (
                  <QuarantineRow
                    key={i.item_id}
                    i={i}
                    blocked={blocked}
                    busy={a.busy}
                    onDecide={(body) =>
                      a.run(async () => {
                        const r = await knowledgeOpsApi(level, tenantKey).decide(i.item_id, body);
                        list.refresh();
                        return r.decision === "confirm" ? "Confirmed: the text stays out of retrieval." : `Released a cleaned copy. Next: ${r.next ?? "not reported"}.`;
                      })
                    }
                  />
                ))}
              </ul>
            );
          }}
        </ResourceGate>
      </div>
    </section>
  );
}

function QuarantineRow({ i, blocked, busy, onDecide }: { i: QuarantineItem; blocked: string | null; busy: boolean; onDecide: (b: { decision: "confirm" | "release"; cleaned_content?: string; reason?: string }) => void }) {
  const id = useId();
  const [cleaned, setCleaned] = useState("");
  const [reason, setReason] = useState("");
  const off = !!blocked || busy;
  return (
    <li className="card card-pad stack" data-testid="quarantine-item">
      <div>
        <strong>{i.title}</strong> <SyntheticMark synthetic={i.synthetic} />
        <div className="cell-sub">
          {i.source_label} · {i.node_path ?? "node not reported"} · collected {formatUtc(i.collected_at)}
          {i.quarantine_reason ? ` · ${humanize(i.quarantine_reason)}` : ""}
        </div>
      </div>
      <pre className="small" style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", maxHeight: "12rem", overflow: "auto", margin: 0 }} tabIndex={0} aria-label={`Quarantined text of ${i.title}`} data-testid="quarantine-text">
        {i.content}
      </pre>
      <div className="form-grid">
        <div className="field span-2">
          <label htmlFor={`${id}-c`}>Cleaned text (needed to release)</label>
          <textarea id={`${id}-c`} className="textarea" value={cleaned} maxLength={20000} disabled={off} onChange={(e) => setCleaned(e.target.value)} data-testid="quarantine-cleaned" />
        </div>
        <div className="field span-2">
          <label htmlFor={`${id}-r`}>Reason (optional)</label>
          <input id={`${id}-r`} className="input" value={reason} maxLength={500} disabled={off} onChange={(e) => setReason(e.target.value)} />
        </div>
      </div>
      <div className="btn-row">
        <button type="button" className="btn btn-sm btn-danger" disabled={off} onClick={() => onDecide({ decision: "confirm", ...(reason.trim() ? { reason: reason.trim() } : {}) })} data-testid="quarantine-confirm">
          Keep out
        </button>
        <button type="button" className="btn btn-sm" disabled={off || !cleaned.trim()} onClick={() => onDecide({ decision: "release", cleaned_content: cleaned.trim(), ...(reason.trim() ? { reason: reason.trim() } : {}) })} data-testid="quarantine-release">
          Release cleaned copy
        </button>
      </div>
    </li>
  );
}

export function SourceHealthPanel({ mode, level, tenantKey }: { mode: ApiMode; level: OpsLevel; tenantKey: string }) {
  const load = useCallback(() => knowledgeOpsApi(level, tenantKey).health(), [level, tenantKey]);
  const res = useSandbox<SourceHealthList>(mode, load);
  return (
    <section className="card" aria-labelledby={`h-h-${level}`} data-testid="source-health">
      <div className="card-head">
        <div>
          <h2 id={`h-h-${level}`}>Source health</h2>
          <p className="small muted">Freshness and an explainable reliability score. A component without data is listed as missing and left out of the score.</p>
        </div>
      </div>
      <div className="card-body">
        <ResourceGate resources={[res]} header={null} loadingLabel="Loading source health…" rows={1}>
          {() => {
            const d = res.state.data as SourceHealthList;
            return d.sources.length === 0 ? (
              <EmptyState icon="database" title="No source to report on." testId="source-health-empty" />
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th scope="col">Source</th>
                      <th scope="col">Freshness</th>
                      <th scope="col">Reliability</th>
                      <th scope="col">Failures</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.sources.map((s) => (
                      <tr key={s.source_id} data-testid="source-health-row">
                        <td className="cell-title">
                          {s.name}
                          <div className="cell-sub">
                            {humanize(s.source_type)} · {humanize(s.status)}
                            {s.competitor_label ? ` · competitor ${s.competitor_label}` : ""}
                          </div>
                        </td>
                        <td>
                          <ToneBadge tone={freshnessTone(s.freshness)}>{freshnessText(s.freshness)}</ToneBadge>
                          <div className="cell-sub">newest item {formatUtc(s.newest_item_at)}</div>
                        </td>
                        <td>
                          {scoreText(s.reliability.score)}
                          <div className="cell-sub">
                            {Object.entries(s.reliability.components)
                              .filter(([, v]) => v !== null)
                              .map(([k, v]) => `${humanize(k)} ${scoreText(v)}`)
                              .join(" · ")}
                            {s.reliability.missing.length ? ` · missing: ${s.reliability.missing.map(humanize).join(", ")}` : ""}
                          </div>
                        </td>
                        <td className="small">
                          {s.consecutive_failures} in a row
                          <div className="cell-sub">
                            {s.last_error_code ? <code>{s.last_error_code}</code> : "no error recorded"}
                            {s.next_retry_at ? ` · next retry ${formatUtc(s.next_retry_at)}` : ""}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );
          }}
        </ResourceGate>
      </div>
    </section>
  );
}

export function InsightsPanel({ mode, tenant, brand }: { mode: ApiMode; tenant: string; brand: string }) {
  const id = useId();
  const [days, setDays] = useState(30);
  const load = useCallback(() => insightsApi(tenant, brand, days), [tenant, brand, days]);
  const res = useSandbox<KnowledgeInsights>(mode, load);
  return (
    <section className="card" aria-labelledby={`${id}-h`} data-testid="knowledge-insights">
      <div className="card-head">
        <div>
          <h2 id={`${id}-h`}>Trends, opportunities and competitors</h2>
          <p className="small muted">Deterministic counts over the knowledge this brand may read; no model.</p>
        </div>
        <div className="field">
          <label htmlFor={`${id}-w`}>Window</label>
          <select id={`${id}-w`} className="select" value={days} onChange={(e) => setDays(Number(e.target.value))}>
            {[7, 30, 90].map((d) => (
              <option key={d} value={d}>
                {d} days
              </option>
            ))}
          </select>
        </div>
      </div>
      <div className="card-body stack">
        <ResourceGate resources={[res]} header={null} loadingLabel="Loading insights…" rows={2}>
          {() => {
            const d = res.state.data as KnowledgeInsights;
            const trends = trendRows(d);
            const opps = opportunityRows(d);
            const comps = competitorRows(d);
            const short = insufficientHistory(d);
            return (
              <>
                <p className="small muted">
                  {countText(d.items_considered)} items considered <SyntheticMark synthetic={d.synthetic} />
                </p>
                <h3>Trends</h3>
                {short ? <p className="small" data-testid="insights-history">{short}</p> : null}
                {trends.length === 0 ? (
                  <p className="small muted">No topic reaches the minimum number of items.</p>
                ) : (
                  <ul data-testid="insights-trends">
                    {trends.slice(0, 10).map((t) => (
                      <li key={t.topic}>
                        {t.label}: {t.direction ? humanize(t.direction) : "direction not reported"}{" "}
                        <span className="small muted">
                          (now {countText(t.current)}, before {countText(t.previous)}, confidence {scoreText(t.confidence)})
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
                <h3>Opportunities</h3>
                {opps.length === 0 ? (
                  <p className="small muted">No opportunity in this window.</p>
                ) : (
                  <ul data-testid="insights-opportunities">
                    {opps.slice(0, 10).map((o) => (
                      <li key={o.topic}>
                        {o.label}: {scoreText(o.score)} <span className="small muted">{o.rationale ?? "rationale not reported"}</span>
                      </li>
                    ))}
                  </ul>
                )}
                <h3>Competitors</h3>
                {comps.length === 0 ? (
                  <p className="small muted">{humanize(d.competitor_basis)}</p>
                ) : (
                  <ul data-testid="insights-competitors">
                    {comps.map((c) => (
                      <li key={c.id}>
                        {c.name}: {countText(c.items)} items <span className="small muted">{c.topics.join(", ") || "topics not reported"}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </>
            );
          }}
        </ResourceGate>
      </div>
    </section>
  );
}

/** One authorized file for an import source. The backend extracts the text, checks it and records the document. */
export function DocumentImport({ sourceId, level, tenantKey, blocked, onImported }: { sourceId: string; level: OpsLevel; tenantKey: string; blocked: string | null; onImported: (r: KnowledgeRunOut) => void }) {
  const id = useId();
  const [file, setFile] = useState<File | null>(null);
  const a = useAction();
  const error = file ? importFileError(file.name, file.size) : null;
  return (
    <div className="stack">
      <div className="row" style={{ gap: "0.5rem", flexWrap: "wrap" }}>
        <label className="small" htmlFor={id}>
          Import a file ({IMPORT_EXTENSIONS.join(", ")}; up to 2 MiB)
        </label>
        <input id={id} type="file" accept={IMPORT_EXTENSIONS.join(",")} disabled={!!blocked || a.busy} onChange={(e) => setFile(e.target.files?.[0] ?? null)} data-testid="document-file" />
        <button
          type="button"
          className="btn btn-sm"
          disabled={!!blocked || a.busy || !file || !!error}
          onClick={() =>
            a.run(async () => {
              if (!file) return null;
              const bytes = new Uint8Array(await file.arrayBuffer());
              const r = await knowledgeOpsApi(level, tenantKey).importDocument(sourceId, { filename: file.name, content_base64: toBase64(bytes) }, ldKey("document"));
              onImported(r);
              return `${file.name}: ${humanize(r.status)}, ${r.new_count} new, ${r.duplicate_count} duplicate, ${r.quarantined_count} quarantined.`;
            })
          }
          data-testid="document-import"
        >
          Import file
        </button>
      </div>
      {error ? <p className="field-error small" data-testid="document-error">{error}</p> : null}
      <LdStatus a={a} testId="document" />
    </div>
  );
}
