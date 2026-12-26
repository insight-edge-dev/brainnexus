"use client";

/**
 * /benchmark: the real-provider benchmark (Mission 41 Lane E, operator-approved beyond RC4: OP-11, OP-13, OP-16).
 *
 * The twelve Forex / financial-education deliverables of the versioned definition, each with:
 * - its stage, the run status and the synthetic / real label;
 * - preview or playback through the authorized media proxy (registered, brand-authorized assets only);
 * - the QC breakdown and the evidence record;
 * - human acceptance, which is always PENDING.
 *
 * Also shown: the maximum cost per operation of the live first stage (ESTIMATED / PENDING_OWNER, with the conflicts).
 *
 * The console starts MOCK runs only. A live run is human only: it needs an interactive terminal and every activation
 * record and approved cap, and the backend refuses it with every code and zero network calls otherwise. Missing data
 * reads "not reported". Nothing is accepted, approved or published here.
 */
import Link from "next/link";
import { useCallback, useId, useState, type ReactNode } from "react";
import type { ApiMode } from "../../lib/mode";
import {
  LANE_E_LABEL,
  STAGES,
  benchmarkApi,
  costRows,
  deliverableRows,
  evidenceFields,
  runStatusView,
  sampleRows,
  storeUploadsText,
  type BenchmarkDefinition,
  type BenchmarkEvidenceOut,
  type BenchmarkPlanOut,
  type BenchmarkRunList,
  type BenchmarkRunOut,
  type DeliverableRow,
  type PieceWords,
  type SampleRow,
  type OriginView,
  type Preview,
  type Stage,
  type Tone,
} from "../../lib/benchmark-client";
import type { StepAsset } from "../../contracts/generated";
import { contentHref } from "../../lib/content-client";
import { assetPreviewUrl } from "../../lib/creative-client";
import { executionHref } from "../../lib/executions-client";
import { fileKind, libraryHref, stepItem, viewingOrder } from "../../lib/run-files";
import { MediaDeck } from "../m43/MediaViewer";
import { maybe, msText, scoreText, type Maybe } from "../../lib/creative-lab-client";
import { NOT_REPORTED } from "../../lib/reported";
import { formatUtc, shortId } from "../../lib/format";
import { useSandbox } from "../../lib/use-sandbox";
import { pickBrand } from "../../lib/use-workflow";
import { BrandSelect, errText, newKey } from "../forms/shared";
import { MediaBadge } from "../m44/MediaBadge";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, Notice, PageHeader } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { VerdictBadge, useBrands } from "../creative-lab/shared";

const badge = (t: Tone) => (t === "ok" ? "badge-ok" : t === "warn" ? "badge-warn" : t === "bad" ? "badge-bad" : t === "info" ? "badge-info" : "badge-neutral");

function Origin({ o }: { o: OriginView }) {
  return (
    <span title={o.detail} data-testid="benchmark-origin" data-origin={o.synthetic ? "SYNTHETIC" : "REAL"}>
      <MediaBadge of={o} />
    </span>
  );
}

/** Inline preview / playback through the same-origin BFF preview route; controls only, never autoplay. */
function PreviewMedia({ brand, p, label, origin }: { brand: string; p: Preview | null; label: string; origin: OriginView }) {
  if (!p) return <span className="muted small">no preview ({NOT_REPORTED})</span>;
  const src = assetPreviewUrl(brand, p.sha);
  if (!src) return <span className="muted small">no preview (invalid asset hash)</span>;
  const alt = `${label} (${origin.synthetic ? "SYNTHETIC" : "real provider output"})`;
  let media: ReactNode;
  if (p.kind === "image")
    // eslint-disable-next-line @next/next/no-img-element -- authorized same-origin preview bytes, not a static asset
    media = <img src={src} alt={alt} style={{ maxWidth: "100%", maxHeight: 220, objectFit: "contain", display: "block", borderRadius: 6 }} />;
  else if (p.kind === "video") media = <video controls preload="metadata" src={src} aria-label={alt} style={{ maxWidth: "100%", maxHeight: 260, display: "block", borderRadius: 6 }} />;
  else if (p.kind === "audio") media = <audio controls preload="none" src={src} aria-label={alt} style={{ width: "100%", minWidth: 180 }} />;
  else
    media = (
      <a className="btn btn-sm" href={src} target="_blank" rel="noopener noreferrer">
        <Icon name="file" size={14} /> Open preview
      </a>
    );
  return (
    <figure className="media-tile" style={{ margin: 0 }} data-testid="benchmark-preview" data-kind={p.kind}>
      <div className="with-badge" style={{ background: "var(--bg)", display: "flex", alignItems: "center", justifyContent: "center", padding: "0.4rem", minHeight: 60 }}>{p.kind === "audio" ? null : <MediaBadge of={origin} corner />}{media}</div>
      <figcaption className="media-meta">
        {p.kind === "audio" ? <MediaBadge of={origin} /> : null}
        <code className="muted" title={p.sha}>
          {shortId(p.sha, 12)}
        </code>
        <span className="muted">{p.mime ?? `type ${NOT_REPORTED}`}</span>
      </figcaption>
    </figure>
  );
}

function Header({ onRefresh, real = false }: { onRefresh?: () => void; real?: boolean }) {
  return (
    <PageHeader
      eyebrow={LANE_E_LABEL}
      title={
        <>
          Provider Benchmark {real ? null : <SyntheticLabel />}
        </>
      }
      subtitle="The twelve financial-education deliverables through the product pipeline (Central Brain run, creative brief, composition, QC, bounded repair, media store), with the evidence record of each. Mock runs only from this console; a live run is human only and refused without every activation record."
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

const STEP_WORDS: Record<string, string> = {
  openai_image: "Picture", avatar_6: "Presenter video, Avatar VI", avatar_5: "Presenter video, Avatar V", avatar_4: "Presenter video, Avatar IV", avatar_3: "Presenter video, Avatar III", elevenlabs: "Voice",
};

function PlanCard({ plan }: { plan: BenchmarkPlanOut }) {
  const rows = costRows(plan);
  const uploads = storeUploadsText(plan);
  return (
    <section className="card" data-testid="benchmark-plan">
      <div className="card-head">
        <div>
          <h2>Live first stage: maximum cost per operation</h2>
          <p>
            ESTIMATED from planning prices or PENDING_OWNER (no owner-verified rate). This is a plan, not an authorization: nothing here reserves or spends.
          </p>
        </div>
        <span className={`badge ${plan.stage_maximum.startsWith("PENDING_OWNER") ? "badge-warn" : "badge-info"}`} data-testid="benchmark-stage-maximum">
          {plan.stage_maximum.startsWith("PENDING_OWNER") ? "Stage maximum PENDING_OWNER" : plan.stage_maximum}
        </span>
      </div>
      <div className="card-body stack">
        <div className="table-wrap">
          <table>
            <caption>Per operation (provider pipeline of the live stage; media store {plan.media_store})</caption>
            <thead>
              <tr>
                {["Item", "Step", "Provider", "Label", "Maximum", "Derivation"].map((h) => (
                  <th key={h} scope="col">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={`${r.item}-${r.step}`} data-testid="benchmark-cost-row" data-label={r.label}>
                  <th scope="row">{r.item}</th>
                  <td>{STEP_WORDS[r.step] ?? r.step}</td>
                  <td>
                    <code>{r.providerId}</code>
                  </td>
                  <td>
                    <span className={`badge ${r.label === "PENDING_OWNER" ? "badge-warn" : r.label === "ESTIMATED" ? "badge-info" : "badge-neutral"}`}>{r.label}</span>
                  </td>
                  <td className="nowrap">{r.maxUsd}</td>
                  <td className="small muted">{r.derivation}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="small" data-testid="benchmark-stage-max-text">
          Stage maximum: <strong>{plan.stage_maximum}</strong>
        </p>
        {uploads ? (
          <p className="small" data-testid="benchmark-store-uploads">
            Media store uploads: <strong>{uploads}</strong>
          </p>
        ) : null}
        {plan.conflicts.length ? (
          <div className="notice warn" data-testid="benchmark-conflicts">
            <Icon name="alert" size={16} />
            <div>
              <strong>Conflicts the owner must resolve before any live run</strong>
              <ul style={{ margin: "0.3rem 0 0", paddingLeft: "1.1rem" }}>
                {plan.conflicts.map((c, i) => (
                  <li key={i}>
                    <code>{String(c.code ?? NOT_REPORTED)}</code>: {String(c.detail ?? NOT_REPORTED)}
                  </li>
                ))}
              </ul>
            </div>
          </div>
        ) : null}
        {plan.live_command ? (
          <div className="stack" data-testid="benchmark-live-command">
            <span className="small">
              The exact live command (<strong>human only</strong>, interactive terminal, after the approval checklist; refused with every code and no network call otherwise):
            </span>
            <pre className="small" style={{ whiteSpace: "pre-wrap", margin: 0 }}>
              {plan.live_command}
            </pre>
          </div>
        ) : null}
      </div>
    </section>
  );
}

function MockRunForm({ mode, onStarted }: { mode: ApiMode; onStarted: (r: BenchmarkRunOut) => void }) {
  const id = useId();
  const brands = useBrands(mode);
  const [chosen, setChosen] = useState("");
  const brand = pickBrand(brands.state.data?.items, chosen);
  const [stage, setStage] = useState<Stage>("smoke");
  const [scale, setScale] = useState(1);
  const [key, setKey] = useState(newKey);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ tone: "ok" | "bad"; text: string } | null>(null);
  const start = async () => {
    if (!brand || busy) return;
    setBusy(true);
    setMsg(null);
    try {
      const r = await benchmarkApi.startMock({ brand_id: brand, stage, scale }, key);
      setMsg({ tone: "ok", text: `Run ${shortId(r.run_id)}: ${runStatusView(r.status).label}.` });
      onStarted(r);
    } catch (e) {
      setMsg({ tone: "bad", text: errText(e) });
    } finally {
      setKey(newKey());
      setBusy(false);
    }
  };
  return (
    <section className="card" data-testid="benchmark-mock-form">
      <div className="card-head">
        <div>
          <h2>Start a mock run</h2>
          <p>Mock providers and the local renderer only: every output is SYNTHETIC. The run is synchronous and can take minutes (a full stage renders twelve deliverables).</p>
        </div>
      </div>
      <div className="card-body stack">
        <div className="row" style={{ alignItems: "flex-end", gap: "1rem", flexWrap: "wrap" }}>
          {brands.state.data ? <BrandSelect id={`${id}-brand`} brands={brands.state.data.items} value={brand} onChange={setChosen} /> : null}
          <div className="field">
            <label htmlFor={`${id}-stage`}>Stage</label>
            <select id={`${id}-stage`} className="select" value={stage} onChange={(e) => setStage(e.target.value as Stage)}>
              {STAGES.map((s) => (
                <option key={s} value={s}>
                  {s === "smoke" ? "First (D01 + D10 and the samples)" : "Full (all twelve deliverables)"}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor={`${id}-scale`}>Render scale</label>
            <select id={`${id}-scale`} className="select" value={scale} onChange={(e) => setScale(Number(e.target.value))}>
              <option value={1}>1: platform size</option>
              {[2, 3, 4].map((n) => (
                <option key={n} value={n}>
                  1/{n} preview (QC holds it as not deliverable)
                </option>
              ))}
            </select>
          </div>
          <button type="button" className="btn btn-primary" disabled={!brand || busy} onClick={start} data-testid="benchmark-start-mock">
            {busy ? "Running…" : "Start mock run"}
          </button>
        </div>
        {msg ? (
          <div data-testid="benchmark-start-result" data-tone={msg.tone}>
            <Notice tone={msg.tone}>{msg.text}</Notice>
          </div>
        ) : null}
      </div>
    </section>
  );
}

function RunsCard({ list, current, onSelect }: { list: BenchmarkRunList; current: string | null; onSelect: (id: string) => void }) {
  if (!list.items.length)
    return (
      <EmptyState icon="activity" title="No benchmark runs yet" testId="benchmark-runs-empty">
        No benchmark run exists in your scope. Start a mock run above, or run <code>./dev.sh benchmark run --tenant T --brand B</code>.
      </EmptyState>
    );
  return (
    <section className="card" data-testid="benchmark-runs">
      <div className="card-head">
        <div>
          <h2>Runs</h2>
          <p>Benchmark runs in your scope (Central Brain executions; append-only events).</p>
        </div>
      </div>
      <div className="card-body">
        <div className="table-wrap">
          <table>
            <caption>Benchmark runs</caption>
            <thead>
              <tr>
                {["Run", "Brand", "Stage", "Mode", "Status", "Deliverables", "Origin", "Created"].map((h) => (
                  <th key={h} scope="col">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {list.items.map((r) => {
                const sv = runStatusView(r.status);
                return (
                  <tr key={r.run_id} data-testid="benchmark-run-row" data-status={r.status} aria-selected={r.run_id === current}>
                    <th scope="row">
                      <button type="button" className="btn btn-sm btn-ghost" onClick={() => onSelect(r.run_id)} aria-pressed={r.run_id === current}>
                        <code>{shortId(r.run_id)}</code>
                      </button>
                    </th>
                    <td>{r.brand_id}</td>
                    <td>{r.stage ?? NOT_REPORTED}</td>
                    <td>{r.mode ?? NOT_REPORTED}</td>
                    <td>
                      <span className={`badge ${badge(sv.tone)}`} title={sv.detail}>
                        {sv.label}
                      </span>
                    </td>
                    <td className="num">
                      {r.completed} / {r.deliverables}
                    </td>
                    <td>{r.synthetic ? <SyntheticLabel /> : <span className="badge badge-warn">real outputs reported</span>}</td>
                    <td className="nowrap">{formatUtc(r.created_at)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}

/** The files of one deliverable in the shared viewer: every slide, the video with its captions, the narration. */
function DeliverableFiles({ row, brand }: { row: DeliverableRow; brand: string }) {
  const [index, setIndex] = useState(0);
  const [all, setAll] = useState(false);
  const shown = row.files.filter((f) => fileKind(f.mime_type) !== "document" && !/^(layer:|scene_|voiceover_scene)/.test(f.role ?? ""));
  const files = all || !shown.length ? row.files : shown;
  if (!files.length) return null;
  const items = viewingOrder(files).map((f) => stepItem({ ...f, in_content: false } as StepAsset, { contentId: null, tenant: null, brand }));
  const at = Math.min(index, items.length - 1);
  return (
    <div data-testid="benchmark-files">
      <MediaDeck items={items} index={at} onIndex={setIndex} title={`Files of ${row.deliverableId}`}>
        <Link className="btn btn-sm" href={libraryHref(items[at].id, null, brand)}>
          Media library
        </Link>
        {row.files.length > shown.length && shown.length ? (
          <button type="button" className="btn btn-sm" aria-pressed={all} onClick={() => setAll(!all)}>
            {all ? "Only the finished files" : `All ${row.files.length} files`}
          </button>
        ) : null}
      </MediaDeck>
    </div>
  );
}

function DeliverableDetail({ row, brand, ev }: { row: DeliverableRow; brand: string; ev: BenchmarkEvidenceOut | null }) {
  const fields = evidenceFields(ev, row.deliverableId);
  return (
    <div className="stack" data-testid="benchmark-deliverable-detail" data-deliverable={row.deliverableId}>
      <DeliverableFiles row={row} brand={brand} />
      <div className="grid-2">
        <div>
          <h3 className="small">QC breakdown</h3>
          {row.criteria.length ? (
            <table>
              <caption className="sr-only">QC rubric of {row.deliverableId}</caption>
              <thead>
                <tr>
                  <th scope="col">Criterion</th>
                  <th scope="col">Weight</th>
                  <th scope="col">Score</th>
                </tr>
              </thead>
              <tbody>
                {row.criteria.map((c) => (
                  <tr key={c.key} data-failed={String(c.failed === true)}>
                    <th scope="row">{c.label}</th>
                    <td className="num">{c.weight ?? NOT_REPORTED}</td>
                    <td className="num">
                      {c.score ?? NOT_REPORTED}
                      {c.failed ? <span className="badge badge-warn" style={{ marginLeft: 4 }}>failed</span> : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <p className="muted small">Rubric {NOT_REPORTED}.</p>
          )}
          <p className="small">
            Pass score {row.passScore ?? NOT_REPORTED}. Mandatory holds: {row.mandatoryHolds.length ? row.mandatoryHolds.join(", ") : "none"}.
            {row.repair ? <> Repair: {row.repair}.</> : null}
          </p>
          {row.failedChecks.length ? (
            <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }} data-testid="benchmark-failed-checks">
              {row.failedChecks.map((c, i) => (
                <li key={`${c.checkId}-${i}`}>
                  <code>{c.checkId}</code> ({c.severity}){c.detail ? `: ${c.detail}` : ""}
                </li>
              ))}
            </ul>
          ) : null}
          {row.reportId ? (
            <a className="btn btn-sm" href={`/creative/qc?report=${row.reportId}`}>
              <Icon name="check" size={14} /> Open in Creative QC &amp; Output
            </a>
          ) : null}
          {row.contentId ? (
            <Link className="btn btn-sm" href={contentHref(row.contentId, null)} style={{ marginLeft: 6 }}>
              <Icon name="inbox" size={14} /> Open in Content Command Center
            </Link>
          ) : null}
          {row.productionRunId ? (
            <Link className="btn btn-sm" href={executionHref("production", row.productionRunId)} style={{ marginLeft: 6 }} data-testid="benchmark-open-execution">
              <Icon name="activity" size={14} /> See every step
            </Link>
          ) : null}
          {row.heldStages.length ? <p className="small muted">Production run stages held: {row.heldStages.join("; ")}</p> : null}
        </div>
        <div>
          <h3 className="small">Evidence record</h3>
          {fields ? (
            <dl className="kv" data-testid="benchmark-evidence">
              {fields.map((f) => (
                <div key={f.key} style={{ display: "contents" }}>
                  <dt>{f.label}</dt>
                  <dd className={f.notReported ? "muted" : undefined} data-field={f.key} data-not-reported={String(f.notReported)}>
                    {f.text}
                  </dd>
                </div>
              ))}
            </dl>
          ) : (
            <p className="muted small">Evidence record {NOT_REPORTED}.</p>
          )}
        </div>
      </div>
    </div>
  );
}

/** The words of a piece, as they were written for it. */
function Words({ w }: { w: PieceWords }) {
  return (
    <div className="stack" style={{ gap: "0.4rem" }} data-testid="benchmark-words">
      {w.hook ? <p style={{ margin: 0 }}><strong>{w.hook}</strong></p> : null}
      {w.keyMessage ? <p className="small" style={{ margin: 0 }}>{w.keyMessage}</p> : null}
      <ol className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>
        {w.points.map((p, i) => (
          <li key={i}>
            {p.heading ? <strong>{p.heading}: </strong> : null}
            {p.text}
          </li>
        ))}
      </ol>
      {w.closing ? <p className="small" style={{ margin: 0 }}>{w.closing}</p> : null}
      {w.notice ? <p className="small muted" style={{ margin: 0 }}>{w.notice}</p> : null}
      {w.pictures.length ? (
        <details className="small">
          <summary>{w.pictures.length === 1 ? "The picture idea" : `The ${w.pictures.length} picture ideas`}</summary>
          <ul style={{ margin: "0.3rem 0 0", paddingLeft: "1.1rem" }}>
            {w.pictures.map((x, i) => (
              <li key={i}>{x}</li>
            ))}
          </ul>
        </details>
      ) : null}
    </div>
  );
}

/** What is left of the pieces that were not finished: the voice that can be heard, the scripts, and the reason. */
function Unfinished({ rows, samples, brand }: { rows: DeliverableRow[]; samples: SampleRow[]; brand: string }) {
  const left = rows.filter((r) => r.blocked);
  const heard = samples.filter((s) => s.preview);
  if (!left.length) return null;
  return (
    <div data-testid="benchmark-unfinished">
      <h3>What this run paid for and kept</h3>
      <ul className="benchmark-made" aria-label="Kept from unfinished pieces" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 320px), 1fr))" }}>
        {heard.map((s) => (
          <li key={s.sampleId} className="card" data-testid="benchmark-heard">
            <strong>Voice sample</strong>
            <PreviewMedia brand={brand} p={s.preview} label="Voice sample" origin={s.origin} />
          </li>
        ))}
        {left.map((r) => (
          <li key={r.deliverableId} className="card" data-testid="benchmark-left" data-deliverable={r.deliverableId}>
            <span className="small muted">
              {r.deliverableId} · {r.title}
            </span>
            <strong>{r.words ? r.words.title : "No script was kept"}</strong>
            {r.words ? <Words w={r.words} /> : null}
            <details className="small">
              <summary>Why it is not finished</summary>
              <p style={{ margin: "0.3rem 0 0", overflowWrap: "anywhere" }}>{r.blocked}</p>
            </details>
            {r.productionRunId ? (
              <Link className="btn btn-sm" href={executionHref("production", r.productionRunId)}>
                See every step
              </Link>
            ) : null}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** What the run made, first: each finished piece with its player, its content item and its workflow. */
function Finished({ rows, brand, onOpen }: { rows: DeliverableRow[]; brand: string; onOpen: (id: string) => void }) {
  const made = rows.filter((r) => r.inRun && (r.preview || r.files.length));
  if (!made.length) return <p className="muted small" data-testid="benchmark-no-content">This run has made no content yet.</p>;
  return (
    <div data-testid="benchmark-content">
      <h3>What this run made</h3>
      <ul className="benchmark-made" aria-label="Finished pieces">
        {made.map((r) => (
          <li key={r.deliverableId} className="card" data-testid="benchmark-made" data-deliverable={r.deliverableId}>
            <PreviewMedia brand={brand} p={r.preview} label={r.title} origin={r.origin} />
            <strong>{r.title}</strong>
            <span className="small muted">
              {r.platform} · {r.aspect} · {r.files.length} file{r.files.length === 1 ? "" : "s"}
            </span>
            <Origin o={r.origin} />
            {r.finishedLater ? <span className="small muted">Put together after the run, from the files the run had already bought.</span> : null}
            <span className="btn-row">
              {r.contentId ? (
                <Link className="btn btn-sm btn-primary" href={contentHref(r.contentId, null)} aria-label={`Open the content of ${r.title}`}>
                  Open the content
                </Link>
              ) : null}
              {r.productionRunId ? (
                <Link className="btn btn-sm" href={executionHref("production", r.productionRunId)} aria-label={`See how ${r.title} was made`}>
                  How it was made
                </Link>
              ) : null}
              <a className="btn btn-sm" href={`#deliverable-${r.deliverableId}`} onClick={() => onOpen(r.deliverableId)} aria-label={`Files and checks of ${r.title}`}>
                Files and checks
              </a>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function RunDetail({ run, def, ev }: { run: BenchmarkRunOut; def: BenchmarkDefinition; ev: BenchmarkEvidenceOut | null }) {
  const [open, setOpen] = useState<string | null>(null);
  const sv = runStatusView(run.status);
  const samples = sampleRows(run);
  const rows = deliverableRows(def, run);
  const failure = run.failure ?? null;
  const codes = failure && Array.isArray(failure.codes) ? failure.codes.map(String) : [];
  return (
    <section className="card" data-testid="benchmark-run" data-run={run.run_id} data-status={run.status}>
      <div className="card-head">
        <div>
          <h2>
            Run <code>{shortId(run.run_id)}</code> · stage {run.stage ?? NOT_REPORTED} · {run.mode ?? NOT_REPORTED}
          </h2>
          <p>
            Brand {run.brand_id} · requested by {run.requested_by} · {formatUtc(run.created_at)} · definition {run.definition_version ?? NOT_REPORTED}. Human acceptance{" "}
            <strong data-testid="benchmark-human-acceptance">PENDING</strong> · publish <strong>BLOCKED</strong>.
          </p>
        </div>
        <span className={`badge ${badge(sv.tone)}`} title={sv.detail} data-testid="benchmark-run-status">
          {sv.label}
        </span>
      </div>
      <div className="card-body stack">
        {failure ? (
          <div data-testid="benchmark-failure">
            <Notice tone="bad">
              {String(failure.code ?? NOT_REPORTED)}
              {codes.length ? <>: {codes.join(", ")}</> : null}. Network calls {String(failure.network_calls ?? NOT_REPORTED)}.
            </Notice>
          </div>
        ) : null}
        <Finished rows={rows} brand={run.brand_id} onOpen={setOpen} />
        <Unfinished rows={rows} samples={samples} brand={run.brand_id} />
        {samples.length ? (
          <div className="table-wrap">
            <table data-testid="benchmark-samples">
              <caption>Provider samples (L1–L3 through the provider gateway; L4 the composed video)</caption>
              <thead>
                <tr>
                  {["Sample", "Operation", "Provider", "Status", "Origin", "Preview", "Validation"].map((h) => (
                    <th key={h} scope="col">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {samples.map((s) => (
                  <tr key={s.sampleId} data-testid="benchmark-sample-row" data-sample={s.sampleId} data-status={s.status}>
                    <th scope="row">{s.sampleId}</th>
                    <td>{s.op}</td>
                    <td>
                      <code>{s.providerId}</code>
                    </td>
                    <td>
                      {s.status}
                      {s.reason ? <div className="small muted">{s.reason}</div> : null}
                      {s.reconciliation ? <div className="small">{s.reconciliation}</div> : null}
                    </td>
                    <td>
                      <Origin o={s.origin} />
                    </td>
                    <td style={{ minWidth: 160 }}>
                      <PreviewMedia brand={run.brand_id} p={s.preview} label={`${s.sampleId} ${s.op}`} origin={s.origin} />
                    </td>
                    <td>
                      {s.validation}
                      {s.durationMs ? <div className="small muted">{msText(s.durationMs)}</div> : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="muted small">No provider samples in this run.</p>
        )}
        <div className="table-wrap">
          <table data-testid="benchmark-deliverables">
            <caption>The pieces of the benchmark and their status in this run</caption>
            <thead>
              <tr>
                {["Deliverable", "Format", "Platform", "Stages", "Status", "QC verdict", "Score", "Origin", "Preview", "Human acceptance", ""].map((h, i) => (
                  <th key={`${h}-${i}`} scope="col">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {(run.mode === "live" ? rows.filter((r) => r.inRun) : rows).map((r) => (
                <DeliverableRows key={r.deliverableId} r={r} brand={run.brand_id} open={open === r.deliverableId} onToggle={() => setOpen(open === r.deliverableId ? null : r.deliverableId)} ev={ev} />
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}

function DeliverableRows({ r, brand, open, onToggle, ev }: { r: DeliverableRow; brand: string; open: boolean; onToggle: () => void; ev: BenchmarkEvidenceOut | null }) {
  return (
    <>
      <tr id={`deliverable-${r.deliverableId}`} data-testid="benchmark-deliverable-row" data-deliverable={r.deliverableId} data-status={r.status} data-in-run={String(r.inRun)}>
        <th scope="row">
          <strong>{r.deliverableId}</strong>
          <div className="small muted">{r.title}</div>
        </th>
        <td>
          <code>{r.formatKey}</code>
          <div className="small muted">{r.category.replace(/_/g, " ")}</div>
        </td>
        <td>
          {r.platform} · {r.aspect}
        </td>
        <td>{r.stages.join(", ")}</td>
        <td>{r.status}</td>
        <td>{r.inRun ? <VerdictBadge verdict={r.verdict} /> : <span className="muted small">—</span>}</td>
        <td className="num">{r.inRun ? scoreText(r.score) : "—"}</td>
        <td>{r.inRun ? <Origin o={r.origin} /> : <span className="muted small">—</span>}</td>
        <td style={{ minWidth: 160 }}>{r.inRun ? <PreviewMedia brand={brand} p={r.preview} label={r.deliverableId} origin={r.origin} /> : <span className="muted small">—</span>}</td>
        <td>
          <span className="badge badge-hold" data-testid="benchmark-row-acceptance">
            {r.humanAcceptance}
          </span>
        </td>
        <td>
          {r.inRun ? (
            <button type="button" className="btn btn-sm" onClick={onToggle} aria-expanded={open}>
              {open ? "Hide" : "Files, QC & evidence"}
            </button>
          ) : null}
        </td>
      </tr>
      {open ? (
        <tr>
          <td colSpan={11}>
            <DeliverableDetail row={r} brand={brand} ev={ev} />
          </td>
        </tr>
      ) : null}
    </>
  );
}

const NO_RUNS: BenchmarkRunList = { items: [], label: LANE_E_LABEL, synthetic: true };

export function BenchmarkView({ mode }: { mode: ApiMode }) {
  const [selected, setSelected] = useState<string | null>(null);
  const defLoader = useCallback(() => benchmarkApi.definition(), []);
  const def = useSandbox<BenchmarkDefinition>(mode, defLoader);
  const planLoader = useCallback(() => benchmarkApi.plan("smoke", "live"), []);
  const plan = useSandbox<BenchmarkPlanOut>(mode, planLoader);
  const listLoader = useCallback(() => benchmarkApi.runs(), []);
  const list = useSandbox<BenchmarkRunList>(mode, listLoader);
  const current = selected ?? list.state.data?.items[0]?.run_id ?? null;
  const runLoader = useCallback(() => maybe(current ? () => benchmarkApi.run(current) : null), [current]);
  const run = useSandbox<Maybe<BenchmarkRunOut>>(mode, runLoader);
  const evLoader = useCallback(() => maybe(current ? () => benchmarkApi.evidence(current) : null), [current]);
  const ev = useSandbox<Maybe<BenchmarkEvidenceOut>>(mode, evLoader);
  const refresh = () => {
    list.refresh();
    run.refresh();
    ev.refresh();
  };
  if (mode !== "connected-sandbox")
    return (
      <>
        <Header />
        <div className="notice warn" data-testid="benchmark-offline" data-state="OFFLINE">
          <Icon name="info" size={16} />
          <div>
            <strong>The provider benchmark is not available in Offline Demo Mode.</strong> Benchmark runs, their outputs and evidence records are stored by the sandbox backend; no
            sample output is shown in their place. Connect the sandbox backend to use this page.
          </div>
        </div>
      </>
    );
  return (
    <ResourceGate resources={[def, plan, list]} header={<Header />} loadingLabel="Loading the benchmark…" rows={2}>
      {() => (
        <>
          <Header onRefresh={refresh} real={run.state.data?.some === true && run.state.data.d.mode === "live"} />
          <div className="stack">
            <div className="notice info" data-testid="benchmark-scope">
              <Icon name="shield" size={16} />
              <div>
                Mock runs use the mock provider and the local renderer, so every output is a <strong>TEST FIXTURE</strong> and never real evidence. A live run is{" "}
                <strong>human only</strong> (interactive terminal) and is refused before anything is submitted unless every activation record, approved cap and remaining budget
                holds. Nothing is published or uploaded to a platform; YouTube thumbnails are produced, never uploaded. Human acceptance is always PENDING here.
              </div>
            </div>
            <MockRunForm
              mode={mode}
              onStarted={(r) => {
                setSelected(r.run_id);
                list.refresh();
              }}
            />
            <RunsCard list={list.state.data ?? NO_RUNS} current={current} onSelect={setSelected} />
            {run.state.status === "error" ? (
              <div data-testid="benchmark-run-error">
                <Notice tone="bad">
                  The run could not be loaded: {run.state.error?.message ?? NOT_REPORTED} ({run.state.error?.error_code ?? NOT_REPORTED}).
                </Notice>
              </div>
            ) : run.state.data?.some ? (
              <RunDetail run={run.state.data.d} def={def.state.data as BenchmarkDefinition} ev={ev.state.data?.some ? ev.state.data.d : null} />
            ) : null}
            <PlanCard plan={plan.state.data as BenchmarkPlanOut} />
          </div>
        </>
      )}
    </ResourceGate>
  );
}
