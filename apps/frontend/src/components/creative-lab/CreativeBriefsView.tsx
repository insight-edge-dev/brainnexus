"use client";

/**
 * /creative/briefs: structured creative briefs (Mission 41 Lane C, operator-approved beyond RC4: OP-11, OP-13).
 *
 * A batch (1..12 items) is planned by the backend from the playbook (sandbox copy, PENDING compliance review), stored
 * research evidence and ACTIVE Creative DNA hints, with deterministic variation across the batch and a near-duplicate
 * design check. A stored brief shows every field the backend recorded (audience, messaging, evidence, visual direction,
 * typography, artwork requirement, restrictions and safe zones, disclaimers, the verified calculation, content units,
 * claims, timing) and can be rendered: the backend renders it, registers every output, runs QC and stores the report.
 * Briefs are BRIEF_READY_PENDING_HUMAN_REVIEW and approve nothing; outputs are SYNTHETIC and never published.
 */
import { Fragment, useCallback, useId, useMemo, useState, type ReactNode } from "react";
import type { ApiMode } from "../../lib/mode";
import {
  ASPECTS,
  BRIEF_ID,
  batchBody,
  batchErrors,
  batches,
  creativeLabApi,
  emptyCopy,
  emptyData,
  formatsFor,
  maybe,
  mediaPickProblem,
  msText,
  providerMediaBody,
  rightsView,
  originView,
  pieceScore,
  scoreText,
  type Aspect,
  type BatchRow,
  type CreativeLabBatchOut,
  type CreativeLabBriefList,
  type CreativeLabBriefOut,
  type CreativeLabFormatsOut,
  type CreativeLabProductionOut,
  type CreativeLabProviderAsset,
  type Maybe,
  type MediaPick,
} from "../../lib/creative-lab-client";
import { NOT_REPORTED, reported } from "../../lib/reported";
import { formatUtc, reviewWord, shortId } from "../../lib/format";
import { practiceText } from "../../lib/plain-text";
import { useSandbox } from "../../lib/use-sandbox";
import { pickBrand } from "../../lib/use-workflow";
import { OwnRecordsOnly } from "../ClientReadGate";
import { BrandSelect, errText, newKey } from "../forms/shared";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, Notice } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { AiWaits } from "../m45/AiUse";
import { ItemContent } from "./ItemContent";
import { MediaRightsPanel } from "./MediaRightsPanel";
import { Card, Field, LabHeader, LaneNotice, OfflineLab, TextList, VerdictBadge, useBrands } from "./shared";

const EMPTY: CreativeLabBriefList = { label: "", items: [], synthetic: true };
const o = (v: unknown): Record<string, unknown> => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {});
const arr = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const txt = (v: unknown): string => (typeof v === "string" && v ? practiceText(v) : typeof v === "number" || typeof v === "boolean" ? String(v) : NOT_REPORTED);
/** The state of a text, from the recorded code itself. */
const review = (v: unknown): string => reviewWord(typeof v === "string" && v ? v : NOT_REPORTED);
const strs = (v: unknown): string[] | null => (Array.isArray(v) ? v.map((x) => (typeof x === "string" ? x : Array.isArray(x) ? x.join(": ") : JSON.stringify(x))) : null);

const newRow = (): BatchRow => ({ topic: "", topicKey: "", formatKey: "social_static", platform: "whatsapp", aspect: "" });

export function CreativeBriefsView({ mode, initialBrief = null }: { mode: ApiMode; initialBrief?: string | null }) {
  const id = useId();
  const brands = useBrands(mode);
  const [chosen, setChosen] = useState("");
  const brand = pickBrand(brands.state.data?.items, chosen);
  const [selected, setSelected] = useState<string | null>(initialBrief && BRIEF_ID.test(initialBrief) ? initialBrief : null);
  const formatsLoader = useCallback(() => creativeLabApi.formats(), []);
  const formats = useSandbox<CreativeLabFormatsOut>(mode, formatsLoader);
  const listLoader = useCallback(() => (brand ? creativeLabApi.briefs(brand) : Promise.resolve(EMPTY)), [brand]);
  const list = useSandbox<CreativeLabBriefList>(mode, listLoader);
  const current = selected ?? list.state.data?.items[0]?.brief_id ?? null;
  const detailLoader = useCallback(() => maybe(brand && current ? () => creativeLabApi.brief(brand, current) : null), [brand, current]);
  const detail = useSandbox<Maybe<CreativeLabBriefOut>>(mode, detailLoader);

  const header = (
    <LabHeader
      title="Creative Briefs"
      current="/creative/briefs"
      subtitle="The design plan of each piece, kept different from the other pieces of the brand. Render a plan to check how it really looks."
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
        <OfflineLab what="The creative brief planner" />
      </>
    );
  return (
    <ResourceGate resources={[brands, formats, list]} header={header} loadingLabel="Loading creative briefs…" rows={2}>
      {() => (
        <>
          {header}
          <div className="stack">
            <LaneNotice />
            <BrandSelect
              id={`${id}-brand`}
              brands={brands.state.data?.items ?? []}
              value={brand}
              onChange={(v) => {
                setChosen(v);
                setSelected(null);
              }}
            />
            {!brand ? (
              <EmptyState title="No brand to show">Your account has no brand here. Choose the brand of a client in its workspace.</EmptyState>
            ) : (
              <>
                <OwnRecordsOnly><BatchForm
                  brand={brand}
                  formats={formats.state.data as CreativeLabFormatsOut}
                  onCreated={(b) => {
                    list.refresh();
                    if (b.briefs[0] && typeof b.briefs[0].brief_id === "string") setSelected(b.briefs[0].brief_id);
                  }}
                /></OwnRecordsOnly>
                <div className="grid grid-main" style={{ alignItems: "start" }}>
                  <div className="stack">
                    {detail.state.status === "error" && detail.state.error ? (
                      <Notice tone={detail.state.error.status === 403 ? "warn" : "bad"}>
                        Brief could not be loaded: {detail.state.error.message} (<code>{detail.state.error.error_code}</code>).
                      </Notice>
                    ) : !detail.state.data ? (
                      <p className="muted" role="status">
                        <span className="spinner" aria-hidden="true" /> Loading the brief…
                      </p>
                    ) : detail.state.data.some ? (
                      <BriefDetail key={detail.state.data.d.summary.brief_id} brand={brand} out={detail.state.data.d} onProduced={() => {
                          list.refresh();
                          detail.refresh();
                        }}
                      />
                    ) : (
                      <EmptyState title="No stored brief yet" testId="creative-briefs-empty">
                        Plan a batch above: each item becomes a structured brief stored for this brand.
                      </EmptyState>
                    )}
                  </div>
                  <BriefList items={list.state.data?.items ?? []} current={current} onSelect={setSelected} />
                </div>
                <MediaRightsPanel key={brand} brand={brand} onChanged={detail.refresh} />
              </>
            )}
          </div>
        </>
      )}
    </ResourceGate>
  );
}

function BatchForm({ brand, formats, onCreated }: { brand: string; formats: CreativeLabFormatsOut; onCreated: (b: CreativeLabBatchOut) => void }) {
  const id = useId();
  const [seed, setSeed] = useState("");
  const [rows, setRows] = useState<BatchRow[]>([newRow()]);
  const [useResearch, setUseResearch] = useState(true);
  const [useDna, setUseDna] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<CreativeLabBatchOut | null>(null);
  const [key, setKey] = useState(newKey);
  const topics = formats.topics.map((t) => ({ key: txt(t.key), label: txt(t.label), calc: typeof t.calculation === "string" ? t.calculation : null }));
  const errors = batchErrors(seed, rows);
  const [open, setOpen] = useState<number | null>(null);
  const update = (i: number, patch: Partial<BatchRow>) => setRows((rs) => rs.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  /** A format that only works with supplied figures or words opens their form at once. */
  const setFormat = (i: number, row: BatchRow, patch: Partial<BatchRow> & { formatKey: string }) => {
    const f = formatsFor(formats, patch.platform ?? row.platform).find((x) => x.key === patch.formatKey);
    update(i, { ...patch, ...(f?.needsData && !row.data ? { data: emptyData() } : {}), ...(f?.needsCopy && !row.copy ? { copy: emptyCopy() } : {}) });
    if (f?.needsData || f?.needsCopy) setOpen(i);
  };
  async function submit() {
    setBusy(true);
    setError(null);
    try {
      const r = await creativeLabApi.createBatch(batchBody(brand, seed, rows, useResearch, useDna), key);
      setResult(r);
      setKey(newKey());
      onCreated(r);
    } catch (e) {
      setError(errText(e));
      setKey(newKey());
    } finally {
      setBusy(false);
    }
  }
  return (
    <Card
      title="Plan a brief batch"
      sub="The same seed and items give the same briefs . Topics come from the test collection, or bring your own words and figures. Numbers only come from a verified calculation or from figures you supply with their source."
      testId="creative-batch-form"
    >
      <div className="grid grid-3">
        <div className="field">
          <label htmlFor={`${id}-seed`}>Batch seed</label>
          <input id={`${id}-seed`} className="input" value={seed} maxLength={80} onChange={(e) => setSeed(e.target.value)} placeholder="e.g. week-52-whatsapp" />
        </div>
        <label className="check-row" style={{ alignSelf: "end" }}>
          <input type="checkbox" checked={useResearch} onChange={(e) => setUseResearch(e.target.checked)} /> Use stored research evidence (no fetch)
        </label>
        <label className="check-row" style={{ alignSelf: "end" }}>
          <input type="checkbox" checked={useDna} onChange={(e) => setUseDna(e.target.checked)} /> Use ACTIVE Creative DNA insights
        </label>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>#</th>
              <th>Topic</th>
              <th>Platform</th>
              <th>Format</th>
              <th>Aspect</th>
              <th>Large picture</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => {
              const fmts = formatsFor(formats, r.platform);
              const fmt = fmts.find((f) => f.key === r.formatKey);
              return (
                <Fragment key={i}>
                <tr data-testid="creative-batch-row">
                  <td>{i + 1}</td>
                  <td>
                    <select
                      className="select"
                      aria-label={`Item ${i + 1} topic`}
                      value={r.topicKey}
                      onChange={(e) => {
                        const t = topics.find((x) => x.key === e.target.value);
                        update(i, { topicKey: e.target.value, topic: t ? t.label : "" });
                      }}
                    >
                      <option value="">{r.topic && !r.topicKey ? `Own topic: ${r.topic}` : "Choose a playbook topic…"}</option>
                      {topics.map((t) => (
                        <option key={t.key} value={t.key}>
                          {t.label}
                          {t.calc ? ` (verified ${t.calc.replace(/_/g, " ")})` : ""}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td>
                    <select
                      className="select"
                      aria-label={`Item ${i + 1} platform`}
                      value={r.platform}
                      onChange={(e) => {
                        const p = e.target.value as BatchRow["platform"];
                        const keep = formatsFor(formats, p).some((f) => f.key === r.formatKey);
                        setFormat(i, r, { platform: p, formatKey: keep ? r.formatKey : (formatsFor(formats, p)[0]?.key ?? ""), aspect: "", artworkLed: false });
                      }}
                    >
                      <option value="whatsapp">WhatsApp</option>
                      <option value="youtube">YouTube</option>
                    </select>
                  </td>
                  <td>
                    <select className="select" aria-label={`Item ${i + 1} format`} value={r.formatKey} onChange={(e) => setFormat(i, r, { formatKey: e.target.value, aspect: "", artworkLed: false })}>
                      {fmts.map((f) => (
                        <option key={f.key} value={f.key}>
                          {f.label}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td>
                    <select className="select" aria-label={`Item ${i + 1} aspect`} value={r.aspect} onChange={(e) => update(i, { aspect: e.target.value as Aspect | "" })}>
                      <option value="">Primary ({fmt?.aspects[0] ?? NOT_REPORTED})</option>
                      {(fmt?.aspects ?? []).filter((a): a is Aspect => (ASPECTS as readonly string[]).includes(a)).map((a) => (
                        <option key={a} value={a}>
                          {a}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td>
                    <input
                      type="checkbox"
                      aria-label={`Item ${i + 1} large picture`}
                      title={fmt?.artworkLed ? "Use a layout that shows the picture large" : "This format's design is carried by its data, not a picture"}
                      disabled={!fmt?.artworkLed}
                      checked={r.artworkLed === true}
                      onChange={(e) => update(i, { artworkLed: e.target.checked })}
                    />
                  </td>
                  <td>
                    <button type="button" className="btn btn-sm" aria-expanded={open === i} onClick={() => setOpen(open === i ? null : i)} data-testid="creative-item-open">
                      Words and figures
                    </button>
                    <button type="button" className="btn btn-ghost btn-sm" disabled={rows.length === 1} onClick={() => { setOpen(null); setRows((rs) => rs.filter((_, j) => j !== i)); }} aria-label={`Remove item ${i + 1}`}>
                      <Icon name="x" size={14} />
                    </button>
                  </td>
                </tr>
                {open === i ? (
                  <tr>
                    <td colSpan={7}>
                      <ItemContent index={i} row={r} needsData={fmt?.needsData === true} needsCopy={fmt?.needsCopy === true} onChange={(p) => update(i, p)} />
                    </td>
                  </tr>
                ) : null}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
      {formats.refused.length ? (
        <p className="small muted" data-testid="creative-formats-refused">
          Refused by the platform switches (never offered): {formats.refused.map((r) => `${r.format} on ${r.platform} (${r.code})`).join("; ")}.
        </p>
      ) : null}
      <div className="row">
        <button type="button" className="btn btn-sm" disabled={rows.length >= 12} onClick={() => setRows((rs) => [...rs, newRow()])}>
          <Icon name="layers" size={14} /> Add item
        </button>
        <button type="button" className="btn btn-primary btn-sm" disabled={busy || errors.length > 0} onClick={submit} data-testid="creative-batch-submit">
          <Icon name="file" size={14} /> {busy ? "Planning…" : "Plan briefs"}
        </button>
        {errors.length ? <span className="small muted">{errors[0]}</span> : null}
      </div>
      {error ? <Notice tone="bad">Batch refused: {error}</Notice> : null}
      {result ? <BatchResult r={result} /> : null}
    </Card>
  );
}

function BatchResult({ r }: { r: CreativeLabBatchOut }) {
  return (
    <div className="notice ok" data-testid="creative-batch-result">
      <Icon name="check" size={16} />
      <div className="stack" style={{ gap: "0.35rem" }}>
        <span>
          Batch <code>{r.batch_id}</code>: {r.stored.length} stored, {r.existing.length} already stored (same digest). Status {r.status ?? NOT_REPORTED}; approval effect{" "}
          {r.approval_effect ? practiceText(r.approval_effect) : NOT_REPORTED}.
        </span>
        <span className="small">
          Variation: {Object.entries(r.variation).map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`).join(" · ") || NOT_REPORTED}. Near-duplicate designs (similarity ≥ {r.threshold}):{" "}
          {r.design_duplicates.length === 0 ? "none" : r.design_duplicates.map((d) => `${txt(d.a)} ~ ${txt(d.b)} (${txt(d.similarity)})`).join("; ")}. Copy duplicates:{" "}
          {r.copy_duplicates.length === 0 ? "none" : r.copy_duplicates.length}.
        </span>
        <span className="small">
          Research: {o(r.research).requested ? `requested; evidence for ${arr(o(r.research).topics_with_evidence).length} topic(s)` : "not requested"} ({txt(o(r.research).fetch)}). Creative DNA:{" "}
          {o(r.dna).requested ? `requested; preferred families ${arr(o(r.dna).preferred_families).join(", ") || "none"} from ${arr(o(r.dna).profiles).length} ACTIVE profile(s)` : "not requested"}.
        </span>
        <AiWaits n={Number(o(r.research).sources_waiting) || 0} testId="creative-batch-waiting" />
      </div>
    </div>
  );
}

function BriefList({ items, current, onSelect }: { items: CreativeLabBriefList["items"]; current: string | null; onSelect: (id: string) => void }) {
  const groups = batches(items);
  return (
    <Card title="Stored briefs" sub="Newest batch first; each with its latest QC verdict." testId="creative-brief-list">
      {groups.length === 0 ? (
        <p className="muted small">No stored brief for this brand.</p>
      ) : (
        groups.map((g) => (
          <div key={g.batchId} className="stack" style={{ gap: "0.35rem" }}>
            <div className="small muted">
              Batch <code>{g.batchId}</code> · {formatUtc(g.briefs[0]?.created_at)}
            </div>
            <div className="table-wrap">
              <table>
                <tbody>
                  {g.briefs.map((b) => (
                    <tr key={b.brief_id} style={b.brief_id === current ? { background: "var(--primary-soft)" } : undefined}>
                      <td>
                        <button type="button" className="btn btn-ghost btn-sm" onClick={() => onSelect(b.brief_id)} data-testid="creative-brief-pick" style={{ padding: 0 }}>
                          <span className="cell-title" style={{ textAlign: "left" }}>
                            <span>
                              {b.slot + 1}. {b.format_key.replace(/_/g, " ")} · {b.platform}
                            </span>
                            <span className="cell-sub">
                              {b.topic_key} · {b.layout_family.replace(/_/g, " ")}
                            </span>
                          </span>
                        </button>
                      </td>
                      <td>
                        {b.latest_report_id ? (
                          <a href={`/creative/qc?report=${b.latest_report_id}`} title="Open the latest QC report">
                            <VerdictBadge verdict={b.latest_verdict} /> <span className="small">{b.synthetic !== false ? "test fixture" : scoreText(b.latest_score)}</span>
                          </a>
                        ) : (
                          <span className="small muted">no QC report yet</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ))
      )}
    </Card>
  );
}

function Section({ title, children, testId }: { title: string; children: ReactNode; testId?: string }) {
  return (
    <details open data-testid={testId}>
      <summary style={{ fontWeight: 600, fontSize: "0.9rem", cursor: "pointer" }}>{title}</summary>
      <div style={{ paddingTop: "0.5rem" }}>{children}</div>
    </details>
  );
}

function Swatch({ name, hex }: { name: string; hex: string }) {
  const ok = /^#[0-9A-Fa-f]{6}$/.test(hex);
  return (
    <span className="row small" style={{ gap: "0.3rem" }}>
      <span aria-hidden="true" style={{ width: 16, height: 16, borderRadius: 4, border: "1px solid var(--border-strong)", background: ok ? hex : "transparent", display: "inline-block" }} />
      {name.replace(/_/g, " ")} <code>{ok ? hex : NOT_REPORTED}</code>
    </span>
  );
}

function BriefDetail({ brand, out, onProduced }: { brand: string; out: CreativeLabBriefOut; onProduced: () => void }) {
  const b = out.brief;
  const audience = o(b.audience);
  const msg = o(b.messaging);
  const visual = o(b.visual);
  const design = o(visual.design);
  const palette = o(visual.palette);
  const typo = o(visual.typography);
  const artwork = o(visual.artwork);
  const chart = visual.chart ? o(visual.chart) : null;
  const restr = o(b.restrictions);
  const plat = o(restr.platform);
  const calc = b.calculation ? o(b.calculation) : null;
  const timing = b.timing ? o(b.timing) : null;
  const s = out.summary;
  return (
    <>
      <section className="card" data-testid="creative-brief-detail" data-brief={s.brief_id}>
        <div className="card-head">
          <div>
            <h2>
              {txt(arr(b.units).length ? o(arr(b.units)[0]).headline : b.topic)} <SyntheticLabel />
            </h2>
            <p>
              <code>{s.brief_id}</code> · {s.format_key.replace(/_/g, " ")} · {s.platform} · slot {s.slot + 1} of batch <code>{shortId(s.batch_id, 12)}</code> · {txt(b.schema_id)}
            </p>
          </div>
          <span className="badge badge-warn">{s.status.replace(/_/g, " ")}</span>
        </div>
        <div className="card-body stack">
          <dl className="kv">
            <Field label="Integrity">{reported(out.integrity)} (digest re-verified on read)</Field>
            <Field label="Approval effect">
              {practiceText(s.approval_effect)} · human review {txt(b.human_review)}
            </Field>
            <Field label="Latest QC">
              {s.latest_report_id ? (
                <a href={`/creative/qc?report=${s.latest_report_id}`}>
                  <VerdictBadge verdict={s.latest_verdict} /> {s.synthetic !== false ? "test fixture" : scoreText(s.latest_score)}
                </a>
              ) : (
                "no QC report yet"
              )}
            </Field>
          </dl>
          <OwnRecordsOnly><ProduceForm brand={brand} brief={out} onProduced={onProduced} /></OwnRecordsOnly>
        </div>
      </section>
      <Card title="Brief" sub="Every field as stored (bn.creative_brief.v2)." testId="creative-brief-fields">
        <Section title="Audience" testId="creative-brief-audience">
          <dl className="kv">
            <Field label="Segment">{txt(audience.segment)}</Field>
            <Field label="Description">{txt(audience.description)}</Field>
            <Field label="Knowledge level">{txt(audience.knowledge_level)}</Field>
            <Field label="Questions">
              <TextList items={strs(audience.questions)} />
            </Field>
            <Field label="Language / locale">
              {txt(audience.language)} / {txt(audience.locale)} · source {txt(audience.source)}
            </Field>
          </dl>
        </Section>
        <Section title="Messaging" testId="creative-brief-messaging">
          <dl className="kv">
            <Field label="Objective">{txt(msg.objective)}</Field>
            <Field label="Angle">{txt(msg.angle)}</Field>
            <Field label="Hook">
              {txt(msg.hook)} <span className="muted small">({txt(msg.hook_pattern)})</span>
            </Field>
            <Field label="Key message">{txt(msg.key_message)}</Field>
            <Field label="Supporting points">
              <TextList items={strs(msg.supporting_points)} />
            </Field>
            <Field label="Myth / fact">
              {txt(msg.myth)} → {txt(msg.fact)}
            </Field>
            <Field label="Takeaway">{txt(msg.takeaway)}</Field>
            <Field label="CTA">
              {txt(msg.cta)} <span className="muted small">({txt(msg.cta_kind)})</span>
            </Field>
            <Field label="Copy">
              {txt(msg.copy_source)} · {txt(msg.copy_ref)} · <span className="badge badge-warn">{review(msg.copy_status)}</span>
            </Field>
          </dl>
        </Section>
        <Section title="Evidence and research" testId="creative-brief-evidence">
          {arr(b.evidence).length === 0 ? (
            <p className="small muted">No evidence reference recorded.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Reference</th>
                    <th>Kind</th>
                    <th>Used for</th>
                    <th>Rights basis</th>
                  </tr>
                </thead>
                <tbody>
                  {arr(b.evidence).map((e, i) => {
                    const r = o(e);
                    return (
                      <tr key={`${txt(r.ref_id)}-${i}`}>
                        <td>
                          <code>{txt(r.ref_id)}</code>
                          <span className="cell-sub">
                            {txt(r.title)} {r.synthetic !== false ? <SyntheticLabel /> : null}
                          </span>
                        </td>
                        <td>{txt(r.kind)}</td>
                        <td className="small">{txt(r.used_for)}</td>
                        <td className="small">{txt(r.rights_basis)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          <p className="small muted">Creative DNA references used: {arr(b.dna_refs).length ? arr(b.dna_refs).map(txt).join(", ") : "none"}.</p>
        </Section>
        <Section title="Visual direction" testId="creative-brief-visual">
          <dl className="kv">
            <Field label="Concept">{txt(visual.visual_concept)}</Field>
            <Field label="Art direction">{txt(visual.art_direction)}</Field>
            <Field label="Layout">
              {txt(design.layout_family)} · {txt(design.composition)} · {txt(visual.layout_label)}
            </Field>
            <Field label="Hero / density / reading path">
              {txt(visual.hero)} · {txt(visual.density)} · {txt(visual.reading_path)}
            </Field>
            <Field label="Motion language">{txt(design.motion_language)}</Field>
            <Field label="Aspects">
              {arr(visual.aspects).map(txt).join(", ") || NOT_REPORTED} (primary {txt(visual.primary_aspect)})
            </Field>
            <Field label="Palette">
              <span className="chip-row">
                {Object.entries(palette)
                  .filter(([, v]) => typeof v === "string" && v.startsWith("#"))
                  .map(([k, v]) => (
                    <Swatch key={k} name={k} hex={v as string} />
                  ))}
              </span>
              <span className="muted small">scheme {txt(palette.scheme)}</span>
            </Field>
            <Field label="Typography">
              {txt(typo.family)} ({txt(typo.licence)}; {txt(typo.source)}) · scale {txt(typo.type_scale)} ×{txt(typo.ratio)} · {txt(typo.character)}
              <TextList
                items={arr(typo.hierarchy).map((h) => {
                  const r = o(h);
                  return `${txt(r.role)}: weight ${txt(r.weight)}, line height ${txt(r.line_height)}, max ${txt(r.max_lines)} lines, ${txt(r.case)}`;
                })}
              />
            </Field>
            <Field label="Artwork requirement">
              {txt(artwork.style)} · {txt(artwork.subject)} · mood {txt(artwork.mood)} · route {txt(artwork.provider_route)} · stand-in {txt(artwork.stand_in)}
              <div className="small muted">Prohibited imagery: {arr(artwork.prohibited_imagery).map(txt).join(", ") || "none"}</div>
            </Field>
            <Field label="Chart">{chart ? `${txt(chart.chart_kind)} of ${txt(chart.calc_kind)} (${arr(chart.series).map(txt).join(", ")}, ${txt(chart.unit)}; labels from ${txt(chart.labels_from)})` : "none"}</Field>
            <Field label="Creative DNA influence">
              <TextList items={strs(visual.dna_influence)} />
            </Field>
          </dl>
        </Section>
        <Section title="Restrictions and platform" testId="creative-brief-restrictions">
          <dl className="kv">
            <Field label="Platform">
              {txt(plat.platform)} · {txt(plat.base_spec)} ({txt(plat.spec_status)}) · units {txt(plat.min_units)}–{txt(plat.max_units)} · duration{" "}
              {plat.max_duration_ms ? `${txt(plat.min_duration_ms)}–${txt(plat.max_duration_ms)} ms` : "not applicable"}
            </Field>
            <Field label="Frames and safe zones">
              <TextList
                items={arr(plat.frames).map((f) => {
                  const r = o(f);
                  const z = o(r.safe_zone);
                  return `${txt(r.aspect)} ${txt(r.width)}×${txt(r.height)}: safe top ${txt(z.top_px)} / bottom ${txt(z.bottom_px)} / left ${txt(z.left_px)} / right ${txt(z.right_px)} px (${txt(z.status)})`;
                })}
              />
            </Field>
            <Field label="Publish">{txt(plat.publish)}</Field>
            <Field label="Brand">
              <TextList items={strs(restr.brand)} />
            </Field>
            <Field label="Financial">
              <TextList items={strs(restr.financial)} />
            </Field>
            <Field label="Prohibited imagery">{arr(restr.prohibited_imagery).map(txt).join(", ") || "none"}</Field>
          </dl>
        </Section>
        <Section title="Disclaimers and claims" testId="creative-brief-claims">
          <TextList
            items={arr(b.disclaimers).map((d) => {
              const r = o(d);
              return `${txt(r.kind)}: ${txt(r.text)} (${txt(r.placement)}; ${review(r.status)})`;
            })}
          />
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Claim</th>
                  <th>Kind</th>
                  <th>Support</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {arr(b.claims).map((c, i) => {
                  const r = o(c);
                  return (
                    <tr key={`${txt(r.claim_id)}-${i}`}>
                      <td className="small">{txt(r.statement)}</td>
                      <td className="small">{txt(r.kind)}</td>
                      <td className="small">{arr(r.support).map(txt).join(", ") || "none"}</td>
                      <td>
                        <span className="badge badge-neutral">{review(r.status)}</span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Section>
        {calc ? (
          <Section title="Verified calculation" testId="creative-brief-calculation">
            <dl className="kv">
              <Field label="Kind">
                {txt(calc.kind)} · {txt(calc.calc_id)} · verified {txt(calc.verified)} · market data {txt(calc.market_data)}
              </Field>
              <Field label="Inputs">
                {Object.entries(o(calc.inputs))
                  .map(([k, v]) => `${k.replace(/_/g, " ")} ${txt(v)}`)
                  .join(" · ") || NOT_REPORTED}
              </Field>
              <Field label="Figures">
                <TextList
                  items={arr(calc.figures).map((f) => {
                    const r = o(f);
                    return `${txt(r.text)}: ${txt(r.label)}`;
                  })}
                />
              </Field>
              <Field label="Assumptions">
                <TextList items={strs(calc.assumptions)} />
              </Field>
              <Field label="Method">{txt(calc.method)}</Field>
              <Field label="Disclosure">
                {txt(calc.disclosure)} <span className="badge badge-warn">{review(calc.disclosure_status)}</span>
              </Field>
            </dl>
          </Section>
        ) : null}
        <Section title={`Content units (${arr(b.units).length})`} testId="creative-brief-units">
          <ol style={{ margin: 0, paddingLeft: "1.2rem", display: "grid", gap: "0.6rem" }}>
            {arr(b.units).map((u, i) => {
              const r = o(u);
              return (
                <li key={`${txt(r.unit_id)}-${i}`}>
                  <strong>{txt(r.headline)}</strong>{" "}
                  <span className="muted small">
                    ({txt(r.role)} · {txt(r.layout_family)} · {txt(r.composition)}
                    {r.chart === true ? " · chart" : ""}
                    {r.presenter === true ? " · presenter" : ""})
                  </span>
                  {typeof r.body === "string" && r.body ? <div className="small">{r.body}</div> : null}
                  {arr(r.points).length ? <TextList items={strs(r.points)} /> : null}
                  {typeof r.figure === "string" && r.figure ? (
                    <div className="small">
                      Figure <strong>{r.figure}</strong> {txt(r.figure_label)}
                    </div>
                  ) : null}
                  {typeof r.narration === "string" && r.narration ? <div className="small muted">Narration: {r.narration}</div> : null}
                </li>
              );
            })}
          </ol>
        </Section>
        {timing ? (
          <Section title="Timing plan" testId="creative-brief-timing">
            <dl className="kv">
              <Field label="Voiced">{txt(timing.voiced)}</Field>
              <Field label="Estimate">
                {txt(timing.estimated_ms)} ms at {txt(timing.words_per_second)} words/s (target {txt(timing.target_ms)} ms, bounds {txt(timing.min_ms)}–{txt(timing.max_ms)} ms)
              </Field>
              <Field label="Scenes">{arr(timing.scenes_ms).map(txt).join(" + ")} ms</Field>
              <Field label="Method">{txt(timing.method)}</Field>
            </dl>
          </Section>
        ) : null}
        <Section title="Design fingerprint (near-duplicate check)">
          <p className="small">
            {Object.entries(o(b.design_fingerprint))
              .map(([k, v]) => `${k.replace(/_/g, " ")}: ${txt(v)}`)
              .join(" · ") || NOT_REPORTED}
          </p>
        </Section>
      </Card>
      {out.reports.length ? (
        <Card title="QC reports of this brief" testId="creative-brief-reports">
          <TextList items={out.reports.map((r) => `${r.report_id} · ${r.verdict.replace(/_/g, " ")} · ${pieceScore(r.score, r.synthetic !== false)}${r.repair_kind ? ` · repair ${r.repair_kind}` : ""}`)} />
          <a className="btn btn-sm" href={`/creative/qc?report=${out.reports[out.reports.length - 1].report_id}`}>
            <Icon name="arrow" size={14} /> Open the latest QC report
          </a>
        </Card>
      ) : null}
    </>
  );
}

function ProduceForm({ brand, brief, onProduced }: { brand: string; brief: CreativeLabBriefOut; onProduced: () => void }) {
  const visual = o(brief.brief.visual);
  const kind = txt(brief.brief.format_kind);
  const aspects = useMemo(() => arr(visual.aspects).filter((a): a is Aspect => typeof a === "string" && (ASPECTS as readonly string[]).includes(a)), [visual.aspects]);
  const video = kind === "video";
  const [picked, setPicked] = useState<Aspect[]>(aspects.slice(0, 1));
  const [scale, setScale] = useState(1);
  const [burnIn, setBurnIn] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<CreativeLabProductionOut | null>(null);
  const [key, setKey] = useState(newKey);
  const [pick, setPick] = useState<MediaPick>({ artwork: "", units: {} });
  const units = useMemo(() => (video && o(brief.brief.timing).voiced === true ? arr(brief.brief.units).map(o) : []), [video, brief.brief.timing, brief.brief.units]);
  const media = providerMediaBody(pick);
  const problem = mediaPickProblem(pick, units.map((u) => txt(u.unit_id)));
  const toggle = (a: Aspect) => setPicked((p) => (video ? [a] : p.includes(a) ? p.filter((x) => x !== a) : [...p, a]));
  async function run() {
    setBusy(true);
    setError(null);
    try {
      const r = await creativeLabApi.produce(
        { brand_id: brand, brief_id: brief.summary.brief_id, aspects: picked.length ? picked : undefined, scale, burn_in: burnIn, request_artwork: true, ai_advisory: true, ...(media ? { provider_media: media } : {}) },
        key,
      );
      setResult(r);
      setKey(newKey());
      onProduced();
    } catch (e) {
      setError(errText(e));
      setKey(newKey());
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="stack" data-testid="creative-produce" style={{ gap: "0.5rem", borderTop: "1px solid var(--border)", paddingTop: "0.75rem" }}>
      <strong className="small">Render and run QC</strong>
      <div className="row" style={{ gap: "1rem" }}>
        <span className="row small">
          Aspects:
          {aspects.map((a) => (
            <label key={a} className="row" style={{ gap: "0.25rem" }}>
              <input type={video ? "radio" : "checkbox"} name={`aspect-${brief.summary.brief_id}`} checked={picked.includes(a)} onChange={() => toggle(a)} /> {a}
            </label>
          ))}
        </span>
        <label className="row small" style={{ gap: "0.3rem" }}>
          Size
          <select className="select" style={{ width: "auto" }} value={scale} onChange={(e) => setScale(Number(e.target.value))}>
            <option value={1}>Platform size (deliverable)</option>
            <option value={2}>Preview ½ (held as not deliverable)</option>
            <option value={4}>Preview ¼ (held as not deliverable)</option>
          </select>
        </label>
        {video ? (
          <label className="row small" style={{ gap: "0.3rem" }}>
            <input type="checkbox" checked={burnIn} onChange={(e) => setBurnIn(e.target.checked)} /> Burn in captions
          </label>
        ) : null}
        <button type="button" className="btn btn-primary btn-sm" disabled={busy || problem !== null || (aspects.length > 0 && picked.length === 0)} onClick={run} data-testid="creative-produce-run">
          <Icon name="zap" size={14} /> {busy ? "Rendering…" : "Render"}
        </button>
      </div>
      {kind !== "text" ? <MediaPicker brand={brand} units={units} pick={pick} onPick={setPick} /> : null}
      {problem ? <span className="small" role="status">{problem}</span> : null}
      <span className="small muted">
        Parts without stored provider media use labelled placeholders; rendering never calls a paid provider. The AI evaluation is advisory. Video renders can take a minute.
      </span>
      {error ? <Notice tone="bad">Production refused or failed: {error}</Notice> : null}
      {result ? (
        <div className="notice info" data-testid="creative-produce-result">
          <Icon name="check" size={16} />
          <div>
            Rendered and checked: <VerdictBadge verdict={result.qc.verdict} /> {pieceScore(result.qc.score, originView(result.qc, result.production).synthetic)} · {result.registered_assets} assets registered ·{" "}
            <a href={`/creative/qc?report=${result.qc.report_id}`}>open QC report {result.qc.report_id}</a>
          </div>
        </div>
      ) : null}
    </div>
  );
}

/** Choose stored provider media (image, voice, presenter clip) for a render. Only media the backend can match to a
 * recorded provider request is listed; choosing it generates nothing and costs nothing. */
function MediaPicker({ brand, units, pick, onPick }: { brand: string; units: Record<string, unknown>[]; pick: MediaPick; onPick: (p: MediaPick) => void }) {
  const load = useCallback(() => creativeLabApi.providerMedia(brand), [brand]);
  const { state } = useSandbox("connected-sandbox", load);
  if (state.status === "error") return <Notice tone="warn">Stored AI media could not be loaded: {state.error?.message ?? "unknown error"}. Placeholders are used.</Notice>;
  if (!state.data) return <span className="small muted">Loading stored AI media…</span>;
  const of = (role: string) => (state.data?.items ?? []).filter((a) => a.role === role);
  const name = (a: CreativeLabProviderAsset) =>
    `${a.provider_id} · ${a.width && a.height ? `${a.width}×${a.height}` : msText(a.duration_ms)} · ${formatUtc(a.created_at)} · ${shortId(a.asset_sha256, 8)} · ${rightsView(a).label}`;
  if (!of("artwork").length && !(units.length && (of("narration").length || of("presenter").length)))
    return (
      <span className="small muted" data-testid="creative-media-none">
        No AI-generated media is stored for this brand yet, so placeholders are used.
      </span>
    );
  return (
    <fieldset className="stack" style={{ gap: "0.4rem", border: "1px solid var(--border)", borderRadius: 6, padding: "0.5rem 0.75rem" }} data-testid="creative-media-picker">
      <legend className="small">Stored AI media</legend>
      {of("artwork").length ? (
        <label className="row small">
          Picture
          <select className="select" style={{ width: "auto", maxWidth: "100%" }} value={pick.artwork} onChange={(e) => onPick({ ...pick, artwork: e.target.value })}>
            <option value="">Placeholder artwork</option>
            {of("artwork").map((a) => (
              <option key={a.asset_sha256} value={a.asset_sha256}>
                {name(a)}
              </option>
            ))}
          </select>
        </label>
      ) : null}
      {units.map((u, i) => {
        const id = txt(u.unit_id);
        const clips = u.presenter === true ? of("presenter") : [];
        if (!clips.length && !of("narration").length) return null;
        return (
          <label key={id} className="row small">
            Scene {i + 1} voice
            <select
              className="select"
              style={{ width: "auto", maxWidth: "100%" }}
              value={pick.units[id] ?? ""}
              onChange={(e) => onPick({ ...pick, units: { ...pick.units, [id]: e.target.value } })}
            >
              <option value="">Placeholder timing guide</option>
              {clips.map((a) => (
                <option key={a.asset_sha256} value={`presenter:${a.asset_sha256}`}>
                  Presenter clip · {name(a)}
                </option>
              ))}
              {of("narration").map((a) => (
                <option key={a.asset_sha256} value={`narration:${a.asset_sha256}`}>
                  Voice · {name(a)}
                </option>
              ))}
            </select>
          </label>
        );
      })}
    </fieldset>
  );
}
