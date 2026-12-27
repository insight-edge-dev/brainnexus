"use client";

/**
 * /creative/qc: QC and output view (Mission 41 Lane C, operator-approved beyond RC4: OP-13, OP-16).
 *
 * Shows one stored QC report with the rendered output it judged (previews and playback through the authorized preview
 * route), the weighted rubric, the mandatory overrides (financial accuracy, rights, compliance, authorization hold
 * regardless of the score), every deterministic check, the AI evaluation (advisory, weight 0: it never moves the
 * verdict), the item's report and repair history, and the bounded repair action for the latest REPAIR_REQUIRED report.
 * The backend decides every verdict and enforces the per-item repair limits; a pass is "pending human review" and
 * human acceptance stays NOT_ACCEPTED here (it is a separate, independent step). Publishing stays BLOCKED.
 */
import { useCallback, useId, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import {
  REPORT_ID,
  VERDICTS,
  artworkText,
  budgetText,
  creativeLabApi,
  groupAssets,
  maybe,
  msText,
  orderedChecks,
  originView,
  pieceScore,
  pageViews,
  productionAssets,
  repairEntry,
  repairOffered,
  scoreText,
  scriptView,
  verdictView,
  videoView,
  type CreativeLabFormatsOut,
  type CreativeLabQcList,
  type CreativeLabQcOut,
  type CreativeLabRepairOut,
  type Maybe,
  type Verdict,
} from "../../lib/creative-lab-client";
import { NOT_REPORTED, countText, reported } from "../../lib/reported";
import { formatUtc, shortId } from "../../lib/format";
import { useSandbox } from "../../lib/use-sandbox";
import { pickBrand } from "../../lib/use-workflow";
import { OwnRecordsOnly } from "../ClientReadGate";
import { BrandSelect, errText, newKey } from "../forms/shared";
import { MediaBadge } from "../m44/MediaBadge";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, Notice } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { AssetMedia, Card, Field, LabHeader, LaneNotice, OfflineLab, TextList, VerdictBadge, assetFor, useBrands } from "./shared";

const EMPTY: CreativeLabQcList = { label: "", items: [], synthetic: true };

export function CreativeQcView({ mode, initialReport = null }: { mode: ApiMode; initialReport?: string | null }) {
  const id = useId();
  const brands = useBrands(mode);
  const [chosen, setChosen] = useState("");
  const brand = pickBrand(brands.state.data?.items, chosen);
  const [verdict, setVerdict] = useState<Verdict | "">("");
  const [selected, setSelected] = useState<string | null>(initialReport && REPORT_ID.test(initialReport) ? initialReport : null);
  const formatsLoader = useCallback(() => creativeLabApi.formats(), []);
  const formats = useSandbox<CreativeLabFormatsOut>(mode, formatsLoader);
  const listLoader = useCallback(() => (brand ? creativeLabApi.qcList(brand, verdict ? { verdict } : {}) : Promise.resolve(EMPTY)), [brand, verdict]);
  const list = useSandbox<CreativeLabQcList>(mode, listLoader);
  const current = selected ?? list.state.data?.items[0]?.report_id ?? null;
  const detailLoader = useCallback(() => maybe(brand && current ? () => creativeLabApi.qc(brand, current) : null), [brand, current]);
  const detail = useSandbox<Maybe<CreativeLabQcOut>>(mode, detailLoader);
  const [lastRepair, setLastRepair] = useState<CreativeLabRepairOut | null>(null);

  const header = (
    <LabHeader
      title="Creative QC & Output"
      current="/creative/qc"
      subtitle="The finished designs with their quality check and repairs. A passed check still needs the approval of a person."
      onRefresh={
        mode === "connected-sandbox"
          ? () => {
              list.refresh();
              detail.refresh();
            }
          : undefined
      }
    />
  );
  if (mode !== "connected-sandbox")
    return (
      <>
        {header}
        <OfflineLab what="Creative QC and output" />
      </>
    );
  return (
    <ResourceGate resources={[brands, formats, list]} header={header} loadingLabel="Loading QC reports…" rows={2}>
      {() => (
        <>
          {header}
          <div className="stack">
            <LaneNotice />
            <div className="row" style={{ alignItems: "flex-end", gap: "1rem" }}>
              <BrandSelect
                id={`${id}-brand`}
                brands={brands.state.data?.items ?? []}
                value={brand}
                onChange={(v) => {
                  setChosen(v);
                  setSelected(null);
                }}
              />
              <div className="field">
                <label htmlFor={`${id}-verdict`}>Verdict</label>
                <select id={`${id}-verdict`} className="select" value={verdict} onChange={(e) => {
                    setVerdict(e.target.value as Verdict | "");
                    setSelected(null);
                  }}>
                  <option value="">All verdicts</option>
                  {VERDICTS.map((v) => (
                    <option key={v} value={v}>
                      {verdictView(v).label}
                    </option>
                  ))}
                </select>
              </div>
            </div>
            {!brand ? (
              <EmptyState title="No brand to show">Your account has no brand here. Choose the brand of a client in its workspace.</EmptyState>
            ) : (
              <div className="grid grid-main" style={{ alignItems: "start" }}>
                <div className="stack">
                  {detail.state.status === "error" && detail.state.error ? (
                    <Notice tone={detail.state.error.status === 403 ? "warn" : "bad"}>
                      QC report could not be loaded: {detail.state.error.message} (<code>{detail.state.error.error_code}</code>).
                    </Notice>
                  ) : !detail.state.data ? (
                    <p className="muted" role="status">
                      <span className="spinner" aria-hidden="true" /> Loading the QC report…
                    </p>
                  ) : detail.state.data.some ? (
                    <ReportDetail
                      key={detail.state.data.d.qc.report_id}
                      brand={brand}
                      out={detail.state.data.d}
                      limits={formats.state.data?.repair_limits ?? null}
                      repaired={lastRepair && lastRepair.final.qc.report_id === detail.state.data.d.qc.report_id ? lastRepair : null}
                      onSelect={setSelected}
                      onRepaired={(r) => {
                        setLastRepair(r);
                        setSelected(r.final.qc.report_id);
                        list.refresh();
                      }}
                    />
                  ) : (
                    <EmptyState title="No QC report yet" testId="creative-qc-empty">
                      Produce a stored creative brief from <a href="/creative/briefs">Creative briefs</a>: every production is rendered, checked and stored with its QC report.
                    </EmptyState>
                  )}
                </div>
                <ReportList items={list.state.data?.items ?? []} current={current} onSelect={setSelected} />
              </div>
            )}
          </div>
        </>
      )}
    </ResourceGate>
  );
}

function ReportList({ items, current, onSelect }: { items: CreativeLabQcList["items"]; current: string | null; onSelect: (id: string) => void }) {
  return (
    <Card title="QC reports" sub="Newest first, for the brand in scope (append-only; every repair attempt is its own report)." testId="creative-qc-list">
      {items.length === 0 ? (
        <p className="muted small">No QC report matches.</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Report</th>
                <th>Verdict</th>
                <th className="num">Score</th>
              </tr>
            </thead>
            <tbody>
              {items.map((r) => (
                <tr key={r.report_id} aria-selected={r.report_id === current} style={r.report_id === current ? { background: "var(--primary-soft)" } : undefined}>
                  <td>
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => onSelect(r.report_id)} data-testid="creative-qc-pick" style={{ padding: 0 }}>
                      <span className="cell-title" style={{ textAlign: "left" }}>
                        <code>{r.report_id}</code>
                        <span className="cell-sub">
                          {formatUtc(r.created_at)} · {r.repair_kind ? `repair ${r.repair_kind}${r.strategy ? ` (${r.strategy})` : ""}` : "production"}
                        </span>
                      </span>
                    </button>
                  </td>
                  <td>
                    <VerdictBadge verdict={r.verdict} />
                  </td>
                  <td className="num">{r.synthetic === false ? scoreText(r.score) : <span className="small muted">test fixture</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function ReportDetail({
  brand,
  out,
  limits,
  repaired,
  onSelect,
  onRepaired,
}: {
  brand: string;
  out: CreativeLabQcOut;
  limits: Record<string, number> | null;
  repaired: CreativeLabRepairOut | null;
  onSelect: (id: string) => void;
  onRepaired: (r: CreativeLabRepairOut) => void;
}) {
  const qc = out.qc;
  const v = verdictView(qc.verdict);
  const origin = originView(qc, out.production);
  const rep = repairEntry(out.repair ?? null);
  return (
    <>
      <section className="card" data-testid="creative-qc-report" data-verdict={qc.verdict}>
        <div className="card-head">
          <div>
            <h2>
              <code>{qc.report_id}</code> {origin.synthetic ? <SyntheticLabel /> : null}
            </h2>
            <p>
              {qc.format_key} · brief <a href={`/creative/briefs?brief=${qc.brief_id}`}>{qc.brief_id}</a> · attempt {qc.attempt} · rubric {reported(qc.rubric_version)}
            </p>
          </div>
          <VerdictBadge verdict={qc.verdict} testId="creative-qc-verdict" />
        </div>
        <div className="card-body stack">
          <div className={`notice ${v.tone === "ok" ? "ok" : v.tone === "warn" ? "warn" : v.tone === "bad" ? "bad" : "info"}`}>
            <Icon name={v.tone === "ok" ? "check" : "alert"} size={16} />
            <div>
              <strong>{v.label}.</strong> {v.detail}
            </div>
          </div>
          <dl className="kv">
            <Field label="Score">
              <span data-testid="creative-qc-score">
                {pieceScore(qc.score, origin.synthetic)}
                {origin.synthetic ? null : ` (pass at ${reported(qc.pass_score)})`}
              </span>
            </Field>
            <Field label="Human acceptance">
              <span className="badge badge-warn" data-testid="creative-qc-acceptance">
                {qc.human_acceptance ?? NOT_REPORTED}
              </span>{" "}
              <span className="muted small">{reported(qc.commercial_acceptance)}</span>
            </Field>
            <Field label="Publish">
              <span className="badge badge-hold">{out.publish ?? NOT_REPORTED}</span> <span className="muted small">approval effect {reported(out.approval_effect)}</span>
            </Field>
            <Field label="Output origin">
              <span data-testid="creative-qc-origin" data-synthetic={String(origin.synthetic)}>
                {origin.text}
              </span>
            </Field>
            <Field label="Integrity">
              {reported(out.integrity)} <span className="muted small">(report digest re-verified on read)</span>
            </Field>
            <Field label="Reasons">
              <TextList items={qc.reasons} />
            </Field>
          </dl>
          {qc.mandatory_holds.length > 0 ? (
            <div data-testid="creative-qc-holds">
              <h3 style={{ fontSize: "0.9rem", margin: "0 0 0.4rem" }}>Mandatory overrides (held regardless of the score)</h3>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Gate</th>
                      <th>Check</th>
                      <th>Reason</th>
                    </tr>
                  </thead>
                  <tbody>
                    {qc.mandatory_holds.map((h, i) => (
                      <tr key={`${h.check_id ?? i}`}>
                        <td>
                          <span className="badge badge-bad">{h.category ?? NOT_REPORTED}</span>
                        </td>
                        <td>
                          <code>{h.check_id ?? NOT_REPORTED}</code>
                        </td>
                        <td>{h.reason ?? NOT_REPORTED}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : (
            <p className="small muted" data-testid="creative-qc-holds-none">
              No mandatory override: financial accuracy, rights, compliance and authorization checks did not fail.
            </p>
          )}
          {repaired ? <RepairResult r={repaired} /> : null}
          <OwnRecordsOnly><RepairPanel brand={brand} out={out} limits={limits} onRepaired={onRepaired} /></OwnRecordsOnly>
        </div>
      </section>
      <OutputPanel brand={brand} out={out} />
      <RubricPanel out={out} />
      <ChecksPanel out={out} />
      <AdvisoryPanel out={out} />
      <HistoryPanel out={out} rep={rep} onSelect={onSelect} />
    </>
  );
}

function RepairResult({ r }: { r: CreativeLabRepairOut }) {
  const v = r.final.qc.verdict;
  return (
    <Notice tone={v === "QC_PASSED_PENDING_HUMAN_REVIEW" ? "ok" : v === "HELD" ? "bad" : "warn"}>
      <span data-testid="creative-qc-repair-result">
        Repair finished with this report: {verdictView(v).label} ({pieceScore(r.final.qc.score, originView(r.final.qc, r.final.production).synthetic)}). Attempts used {r.attempts_used} of {r.max_attempts} for this item; reserved{" "}
        {budgetText(r.prior_units + r.reserved_units, r.budget_units)}; {r.registered_assets} assets registered. Strategies:{" "}
        {r.history.map((h) => `${String(h.attempt ?? "?")}: ${String(h.strategy ?? h.verdict ?? NOT_REPORTED)}`).join(" · ") || NOT_REPORTED}.
      </span>
    </Notice>
  );
}

function RepairPanel({ brand, out, limits, onRepaired }: { brand: string; out: CreativeLabQcOut; limits: Record<string, number> | null; onRepaired: (r: CreativeLabRepairOut) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [key, setKey] = useState(newKey);
  const offered = repairOffered(out);
  async function run() {
    setBusy(true);
    setError(null);
    try {
      const r = await creativeLabApi.repair(brand, out.qc.report_id, key);
      setKey(newKey());
      onRepaired(r);
    } catch (e) {
      setError(errText(e));
      setKey(newKey());
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="stack" data-testid="creative-qc-repair" style={{ gap: "0.5rem" }}>
      <div className="row">
        <button type="button" className="btn btn-primary btn-sm" disabled={!offered || busy} onClick={run} data-testid="creative-qc-repair-run">
          <Icon name="refresh" size={14} /> {busy ? "Repairing…" : "Run bounded repair"}
        </button>
        <span className="small muted">
          {offered
            ? `Component-first: only the failing layer, audio or captions are re-rendered when possible. Per item at most ${limits?.max_attempts ?? NOT_REPORTED} attempts and ${limits?.budget_units ?? NOT_REPORTED} render units, reserved before each attempt; HELD when quality stays unacceptable.`
            : out.qc.verdict === "REPAIR_REQUIRED"
              ? "A newer report exists for this brief: only the latest report is repaired."
              : "Only a check that asks for a repair can be repaired. What is held waits for a person, and a passed check still needs the approval of another person."}
        </span>
      </div>
      {error ? <Notice tone="bad">Repair refused or failed: {error}</Notice> : null}
    </div>
  );
}

function OutputPanel({ brand, out }: { brand: string; out: CreativeLabQcOut }) {
  const production = out.production;
  const assets = productionAssets(production);
  const groups = groupAssets(assets);
  const pages = pageViews(production);
  const video = videoView(production);
  const script = scriptView(production);
  const thumb = production && typeof production.thumbnail === "object" && production.thumbnail ? (production.thumbnail as Record<string, unknown>) : null;
  const rights = production && typeof production.rights === "object" && production.rights ? (production.rights as Record<string, unknown>) : null;
  return (
    <Card
      title={
        <>
          Rendered output {assets.some((a) => a.synthetic) ? <MediaBadge of={{ synthetic: true }} /> : null}
        </>
      }
      sub="Stored outputs of this production, loaded through the authorized preview route. Each is labelled with its origin; none is publishable yet."
      testId="creative-qc-output"
    >
      {assets.length === 0 ? <p className="muted small">The production reports no stored output.</p> : null}
      {video ? (
        <div className="stack" data-testid="creative-qc-video" style={{ gap: "0.75rem" }}>
          <div className="grid grid-2" style={{ alignItems: "start" }}>
            {(() => {
              const a = assetFor(assets, video.sha, "video");
              return a ? <AssetMedia brand={brand} asset={{ ...a, kind: a.kind === "file" ? "video" : a.kind }} posterSha={video.posterSha} maxHeight={420} /> : <p className="muted">final video {NOT_REPORTED}</p>;
            })()}
            <dl className="kv">
              <Field label="Frame">
                {video.frame} @ {reported(video.fps)} fps · {reported(video.aspect)}
              </Field>
              <Field label="Duration">{msText(video.durationMs)}</Field>
              <Field label="Technical validation">
                <span className={`badge ${video.validation === "PASS" ? "badge-ok" : video.validation === "FAIL" ? "badge-bad" : "badge-neutral"}`}>{video.validation}</span>
                {video.violations.length ? <TextList items={video.violations} /> : null}
              </Field>
              <Field label="Captions">
                {video.captions.cues === null ? NOT_REPORTED : `${video.captions.cues} cues`}
                {video.captions.cues ? ` · ${video.captions.burnedIn === true ? "burned in" : video.captions.burnedIn === false ? "sidecar only" : `burn-in ${NOT_REPORTED}`}` : " (no voiced narration: no captions)"}
              </Field>
              <Field label="Audio">
                {reported(video.audio.voice ?? (video.audio.music ? "no narration" : null))}; {reported(video.audio.music)}; ducked {String(video.audio.ducked ?? NOT_REPORTED)}, normalized{" "}
                {String(video.audio.normalized ?? NOT_REPORTED)} ({reported(video.audio.target)}), music gain {reported(video.audio.gainDb)} dB
              </Field>
              {video.presenter ? (
                <Field label="Presenter">
                  provider {reported(video.presenter.providerId)} · {video.presenter.synthetic === false ? "reported real" : "TEST DATA placeholder (simulated AI service)"}
                </Field>
              ) : null}
              {video.repairedComponents.length ? <Field label="Repaired components">{video.repairedComponents.join(", ")}</Field> : null}
            </dl>
          </div>
          {video.audioSha ? (
            <div style={{ maxWidth: 520 }}>
              {(() => {
                const a = assetFor(assets, video.audioSha, "audio_mix");
                return a ? <AssetMedia brand={brand} asset={{ ...a, kind: a.kind === "file" ? "audio" : a.kind }} /> : null;
              })()}
            </div>
          ) : null}
          {video.scenes.length ? (
            <div>
              <h3 style={{ fontSize: "0.9rem", margin: "0 0 0.4rem" }}>Scene timeline (composed key frames)</h3>
              <div className="media-grid" style={{ padding: 0 }}>
                {video.scenes.map((s) => {
                  const a = assetFor(assets, s.keyframeSha, "scene_keyframe");
                  return a ? (
                    <AssetMedia
                      key={s.sceneId}
                      brand={brand}
                      asset={{ ...a, kind: a.kind === "file" ? "image" : a.kind }}
                      maxHeight={200}
                      caption={
                        <span className="small">
                          {s.sceneId} · {reported(s.role)} · {reported(s.layout)}
                          {s.presenter ? " · presenter" : ""} · {msText(s.startMs)} + {msText(s.durationMs)}
                        </span>
                      }
                    />
                  ) : (
                    <p key={s.sceneId} className="muted small">
                      {s.sceneId}: key frame {NOT_REPORTED}
                    </p>
                  );
                })}
              </div>
            </div>
          ) : null}
          {video.captions.srt ? (
            <details>
              <summary className="small">Captions (SRT, narration-timed)</summary>
              <pre className="small" style={{ whiteSpace: "pre-wrap", maxHeight: 240, overflow: "auto" }} data-testid="creative-qc-srt">
                {video.captions.srt}
              </pre>
            </details>
          ) : null}
        </div>
      ) : null}
      {pages.length ? (
        <div className="stack" data-testid="creative-qc-pages" style={{ gap: "0.75rem" }}>
          <div className="media-grid" style={{ padding: 0, gridTemplateColumns: "repeat(auto-fill, minmax(240px, 1fr))" }}>
            {pages.map((p) => {
              const a = assetFor(assets, p.sha, p.role ?? "static");
              return a ? (
                <AssetMedia
                  key={p.pageId}
                  brand={brand}
                  asset={{ ...a, kind: a.kind === "file" ? "image" : a.kind }}
                  maxHeight={420}
                  caption={
                    <span className="small">
                      {p.pageId} · {reported(p.layoutFamily)} · {p.frame} · validation{" "}
                      <span className={`badge ${p.validation === "PASS" ? "badge-ok" : p.validation === "FAIL" ? "badge-bad" : "badge-neutral"}`}>{p.validation}</span>
                    </span>
                  }
                />
              ) : (
                <p key={p.pageId} className="muted small">
                  {p.pageId}: image {NOT_REPORTED}
                </p>
              );
            })}
          </div>
          <details>
            <summary className="small">Component layers (which layers this render re-rendered and which it reused)</summary>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Page</th>
                    {["background", "artwork", "surface", "chart", "typography"].map((l) => (
                      <th key={l}>{l}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {pages.map((p) => (
                    <tr key={p.pageId}>
                      <td>
                        <code>{p.pageId}</code>
                      </td>
                      {["background", "artwork", "surface", "chart", "typography"].map((l) => {
                        const layer = p.layers.find((x) => x.name === l);
                        return (
                          <td key={l} className="small">
                            {layer ? (
                              <>
                                <span className={`badge ${layer.rendered ? "badge-accent" : "badge-neutral"}`}>{layer.rendered ? "rendered" : "reused"}</span> <code title={layer.sha}>{shortId(layer.sha, 8)}</code>
                              </>
                            ) : (
                              <span className="muted">{NOT_REPORTED}</span>
                            )}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </div>
      ) : null}
      {thumb && typeof thumb.asset_sha256 === "string" ? (
        <div style={{ maxWidth: 420 }} data-testid="creative-qc-thumbnail">
          {(() => {
            const a = assetFor(assets, thumb.asset_sha256 as string, "thumbnail");
            return a ? <AssetMedia brand={brand} asset={{ ...a, kind: a.kind === "file" ? "image" : a.kind }} caption={<span className="small">YouTube thumbnail from the lead unit</span>} /> : null;
          })()}
        </div>
      ) : null}
      {script ? (
        <div data-testid="creative-qc-script">
          <h3 style={{ fontSize: "0.9rem", margin: "0 0 0.4rem" }}>
            Script and captions · {msText(script.durationMs)} · {countText(script.cues)} cues
          </h3>
          <ol style={{ margin: 0, paddingLeft: "1.2rem", display: "grid", gap: "0.5rem" }}>
            {script.sections.map((s, i) => (
              <li key={`${s.unitId ?? i}`}>
                <strong>{s.onScreen}</strong> <span className="muted small">({msText(s.startMs)})</span>
                <div className="small">{s.narration}</div>
              </li>
            ))}
          </ol>
          {script.captionErrors.length ? <Notice tone="warn">Caption problems: {script.captionErrors.join("; ")}</Notice> : null}
        </div>
      ) : null}
      {groups.supporting.length || groups.records.length ? (
        <details>
          <summary className="small">
            Supporting media and stored records ({groups.supporting.length + groups.records.length + groups.layers.length})
          </summary>
          <div className="media-grid" style={{ padding: "0.5rem 0 0" }}>
            {[...groups.supporting.filter((a) => a.role !== "scene_keyframe" && a.role !== "audio_mix"), ...groups.records].map((a) => (
              <AssetMedia key={`${a.role}-${a.sha}`} brand={brand} asset={a} maxHeight={200} />
            ))}
          </div>
        </details>
      ) : null}
      <dl className="kv">
        <Field label="Artwork">{artworkText(production)}</Field>
        <Field label="Rights">
          {rights ? (
            <>
              publishable {String(rights.publishable ?? NOT_REPORTED)} · {reported(rights.records as number | undefined)} provenance records ·{" "}
              {Array.isArray(rights.not_cleared) ? `${rights.not_cleared.length} not cleared` : `not cleared ${NOT_REPORTED}`}
            </>
          ) : (
            NOT_REPORTED
          )}
        </Field>
      </dl>
    </Card>
  );
}

function RubricPanel({ out }: { out: CreativeLabQcOut }) {
  const qc = out.qc;
  const fixture = originView(qc, out.production).synthetic;
  return (
    <Card title="Rubric breakdown" sub="Weighted criteria (operator OP-16). Severity-weighted deterministic checks per criterion; the AI evaluation carries weight 0." testId="creative-qc-rubric">
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Criterion</th>
              <th className="num">Weight</th>
              <th className="num">Points</th>
              <th className="num">Checks</th>
              <th className="num">Failed</th>
              <th>Share</th>
            </tr>
          </thead>
          <tbody>
            {qc.criteria.map((c) => (
              <tr key={c.key} data-testid="creative-qc-criterion" data-key={c.key}>
                <th>
                  {c.label}
                  {c.key === "financial_accuracy" ? <span className="badge badge-bad" style={{ marginLeft: 6 }}>gate</span> : null}
                </th>
                <td className="num">{c.weight}</td>
                <td className="num">{c.points}</td>
                <td className="num">{c.checks}</td>
                <td className="num">{c.failed}</td>
                <td style={{ minWidth: 120 }}>
                  <div className="meter" aria-label={`${Math.round(c.score * 100)}%`}>
                    <span style={{ width: `${Math.max(0, Math.min(100, c.score * 100))}%` }} />
                  </div>
                </td>
              </tr>
            ))}
            <tr>
              <th>Total</th>
              <td className="num">{qc.criteria.reduce((n, c) => n + c.weight, 0)}</td>
              <td className="num" data-testid="creative-qc-total">
                {fixture ? "—" : qc.score}
              </td>
              <td colSpan={3} className="small muted">
                {fixture ? "Test fixture: these points judge the layout only, so there is no total." : `Pass at ${reported(qc.pass_score)} with no failing major check.`} Rights, compliance and authorization are gates, not weighted.
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function ChecksPanel({ out }: { out: CreativeLabQcOut }) {
  const checks = orderedChecks(out.qc.checks);
  const failing = checks.filter((c) => !c.passed).length;
  return (
    <Card title={`Checks (${failing} failing of ${checks.length})`} sub="Deterministic checks on the stored render, failing first. Repairable ones drive the bounded component repair." testId="creative-qc-checks">
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Check</th>
              <th>Criterion</th>
              <th>Severity</th>
              <th>Result</th>
              <th>Detail</th>
            </tr>
          </thead>
          <tbody>
            {checks.map((c, i) => (
              <tr key={`${c.check_id}-${c.target ?? ""}-${i}`} data-testid="creative-qc-check" data-passed={String(c.passed)}>
                <td>
                  <code>{c.check_id}</code>
                  <span className="cell-sub">
                    {c.component}
                    {c.target ? ` · ${c.target}` : ""}
                  </span>
                </td>
                <td className="small">{c.criterion.replace(/_/g, " ")}</td>
                <td>
                  <span className={`badge ${c.severity === "blocker" || c.severity === "major" ? "badge-warn" : "badge-neutral"}`}>{c.severity}</span>
                </td>
                <td>
                  {c.passed ? <span className="badge badge-ok">pass</span> : <span className="badge badge-bad">fail</span>}
                  {!c.passed && c.repairable ? <span className="badge badge-info" style={{ marginLeft: 4 }}>repairable</span> : null}
                </td>
                <td className="small">{c.detail}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function AdvisoryPanel({ out }: { out: CreativeLabQcOut }) {
  const a = out.qc.advisory;
  const scores = (a.scores ?? []).filter((s): s is Record<string, unknown> => !!s && typeof s === "object");
  return (
    <Card title="AI evaluation (advisory)" sub="The opinion of an AI service (simulated here). It is recorded and never changes the result." testId="creative-qc-advisory">
      <dl className="kv">
        <Field label="Run">{a.kind === "not_run" ? "not run" : a.kind}</Field>
        <Field label="Provider">
          {a.provider_id} {a.synthetic !== false ? <SyntheticLabel /> : null}
        </Field>
        <Field label="Note">{a.note ? a.note : <span className="muted">none</span>}</Field>
      </dl>
      {scores.length ? (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Criterion</th>
                <th className="num">Score</th>
                <th>Rationale</th>
              </tr>
            </thead>
            <tbody>
              {scores.map((s, i) => (
                <tr key={i}>
                  <td>{reported((s.criterion ?? s.name ?? s.key) as string | undefined)}</td>
                  <td className="num">{reported((s.score ?? s.value) as number | undefined)}</td>
                  <td className="small">{reported((s.feedback ?? s.rationale ?? s.note ?? s.reason) as string | undefined)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="small muted">No advisory scores reported.</p>
      )}
    </Card>
  );
}

function HistoryPanel({ out, rep, onSelect }: { out: CreativeLabQcOut; rep: ReturnType<typeof repairEntry>; onSelect: (id: string) => void }) {
  return (
    <Card title="Repair history" sub="Every report of this brief, oldest first. Attempts and limit holds are append-only rows." testId="creative-qc-history">
      {rep ? (
        <div className="notice info" data-testid="creative-qc-repair-entry">
          <Icon name="refresh" size={16} />
          <div>
            <strong>This report is a repair {rep.kind}</strong>
            {rep.ofReportId ? (
              <>
                {" "}
                of{" "}
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => onSelect(rep.ofReportId as string)} style={{ padding: 0 }}>
                  <code>{rep.ofReportId}</code>
                </button>
              </>
            ) : null}
            {rep.kind === "attempt" ? (
              <>
                : attempt {reported(rep.attempt)}, strategy {reported(rep.strategy)}, cost {reported(rep.costUnits)} units, reserved {budgetText(rep.reservedUnits, rep.budgetUnits)}.
                <ul style={{ margin: "0.3rem 0 0", paddingLeft: "1.1rem" }}>
                  {rep.actions.map((a, i) => (
                    <li key={i} className="small">
                      <strong>{a.component}</strong>
                      {a.targets.length ? ` on ${a.targets.join(", ")}` : ""}: {a.detail} (checks {a.checks.join(", ") || NOT_REPORTED})
                    </li>
                  ))}
                </ul>
              </>
            ) : (
              <>: {reported(rep.reason)}</>
            )}
          </div>
        </div>
      ) : null}
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Report</th>
              <th>Kind</th>
              <th>Verdict</th>
              <th className="num">Score</th>
            </tr>
          </thead>
          <tbody>
            {out.history.map((h) => (
              <tr key={h.report_id} style={h.report_id === out.qc.report_id ? { background: "var(--primary-soft)" } : undefined}>
                <td>
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => onSelect(h.report_id)} style={{ padding: 0 }}>
                    <code>{h.report_id}</code>
                  </button>
                  <span className="cell-sub">{formatUtc(h.created_at)}</span>
                </td>
                <td className="small">{h.repair_kind ? `repair ${h.repair_kind}${h.strategy ? ` · ${h.strategy}` : ""}` : "production"}</td>
                <td>
                  <VerdictBadge verdict={h.verdict} />
                </td>
                <td className="num">{h.synthetic === false ? scoreText(h.score) : <span className="small muted">test fixture</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}
