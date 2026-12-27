"use client";

/**
 * /creative/dna: Creative DNA library (Mission 41 Lane C, operator-approved beyond RC4: OP-07).
 *
 * Profiles are analysed by the backend from the brand's ELIGIBLE references only (a recorded permission basis, a source
 * and reference that are not revoked), over stored metadata (no fetch). Each profile records twelve dimensions as
 * controlled-vocabulary values ("recorded" from stored observations, "derived" from stored numbers or the title's shape,
 * or "not reported"), its provenance, and salted shingle hashes used only to prove a brief copies no reference text.
 * No text, URL, colour, logo or media of a reference is stored or shown. A revoked source or reference stops informing
 * briefs at once (read-time status). Briefs use the insights for original designs, never copies.
 */
import { useCallback, useId, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import { creativeLabApi, dnaInsights, dnaStatusView, maybe, toneBadge, type CreativeLabDnaAnalyzeOut, type CreativeLabDnaLibrary, type Maybe } from "../../lib/creative-lab-client";
import { NOT_REPORTED } from "../../lib/reported";
import { formatUtc } from "../../lib/format";
import { useSandbox } from "../../lib/use-sandbox";
import { pickBrand } from "../../lib/use-workflow";
import { OwnRecordsOnly } from "../ClientReadGate";
import { BrandSelect, errText, newKey } from "../forms/shared";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, Notice } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { Card, Field, LabHeader, LaneNotice, OfflineLab, TextList, useBrands } from "./shared";

const o = (v: unknown): Record<string, unknown> => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {});
const txt = (v: unknown): string => (typeof v === "string" && v ? v : typeof v === "number" ? String(v) : NOT_REPORTED);

export function CreativeDnaView({ mode }: { mode: ApiMode }) {
  const id = useId();
  const brands = useBrands(mode);
  const [chosen, setChosen] = useState("");
  const brand = pickBrand(brands.state.data?.items, chosen);
  const libLoader = useCallback(() => maybe(brand ? () => creativeLabApi.dna(brand) : null), [brand]);
  const lib = useSandbox<Maybe<CreativeLabDnaLibrary>>(mode, libLoader);
  const header = <LabHeader title="Creative DNA" current="/creative/dna" subtitle="What the brand's own reference designs have in common, used for new original designs." onRefresh={mode === "connected-sandbox" ? lib.refresh : undefined} />;
  if (mode !== "connected-sandbox")
    return (
      <>
        {header}
        <OfflineLab what="The Creative DNA library" />
      </>
    );
  return (
    <ResourceGate resources={[brands, lib]} header={header} loadingLabel="Loading the Creative DNA library…" rows={2}>
      {() => (
        <>
          {header}
          <div className="stack">
            <LaneNotice />
            <BrandSelect id={`${id}-brand`} brands={brands.state.data?.items ?? []} value={brand} onChange={setChosen} />
            {!brand || !lib.state.data?.some ? (
              <EmptyState title="No brand to show">Your account has no brand here. Choose the brand of a client in its workspace.</EmptyState>
            ) : (
              <Library brand={brand} lib={lib.state.data.d} onAnalyzed={lib.refresh} />
            )}
          </div>
        </>
      )}
    </ResourceGate>
  );
}

function Library({ brand, lib, onAnalyzed }: { brand: string; lib: CreativeLabDnaLibrary; onAnalyzed: () => void }) {
  const hints = o(lib.hints);
  const fams = Array.isArray(hints.preferred_families) ? hints.preferred_families.map(txt) : null;
  const notes = Array.isArray(hints.notes) ? hints.notes.map(txt) : null;
  return (
    <>
      <div className="notice info" data-testid="creative-dna-rules">
        <Icon name="lock" size={16} />
        <div>
          Stored per profile: vocabulary values, derived numbers and salted shingle hashes only. No text, URL, colour, logo or media of a reference is kept or shown, and briefs are
          checked against the hashes so no reference text is copied. Analyzer <code>{lib.analyzer}</code>; fetch: {lib.fetch ?? NOT_REPORTED}.
        </div>
      </div>
      <OwnRecordsOnly><Analyze brand={brand} onAnalyzed={onAnalyzed} /></OwnRecordsOnly>
      <Card title="Insights informing briefs" sub="From ACTIVE profiles only (a revoked source or reference never informs a brief)." testId="creative-dna-hints">
        {lib.active === 0 ? (
          <p className="small muted">No ACTIVE profile: briefs are planned without Creative DNA hints.</p>
        ) : (
          <dl className="kv">
            <Field label="Preferred layout families">{fams && fams.length ? fams.map((f) => f.replace(/_/g, " ")).join(", ") : "none"}</Field>
            <Field label="Basis">
              <TextList items={notes} />
            </Field>
          </dl>
        )}
      </Card>
      <Card
        title={
          <>
            Library ({lib.profiles.length} profiles, {lib.active} active) <SyntheticLabel />
          </>
        }
        sub={`Twelve dimensions: ${lib.dimensions.map((d) => d.replace(/_/g, " ")).join(", ")}.`}
        testId="creative-dna-library"
      >
        {lib.profiles.length === 0 ? (
          <p className="small muted">No profile yet. Analyze the brand&apos;s eligible references above.</p>
        ) : (
          lib.profiles.map((p) => <Profile key={txt(p.profile_id)} p={p} dimensions={lib.dimensions} />)
        )}
      </Card>
    </>
  );
}

function Profile({ p, dimensions }: { p: Record<string, unknown>; dimensions: string[] }) {
  const st = dnaStatusView(typeof p.status === "string" ? p.status : null);
  const prov = o(p.provenance);
  const ins = dnaInsights(p, dimensions);
  const reported = ins.filter((i) => i.status !== "not_reported" && i.status !== NOT_REPORTED).length;
  return (
    <details className="card card-pad" data-testid="creative-dna-profile" data-status={txt(p.status)}>
      <summary className="row" style={{ cursor: "pointer" }}>
        <code>{txt(p.profile_id)}</code>
        <span className={`badge ${toneBadge(st.tone)}`} title={st.detail}>
          {st.label}
        </span>
        <span className="small muted">
          reference <code>{txt(p.reference_id)}</code> · permission {txt(p.permission_basis)} · {reported} of {dimensions.length} dimensions reported · {formatUtc(typeof p.created_at === "string" ? p.created_at : null)}
        </span>
        {p.synthetic !== false ? <SyntheticLabel /> : null}
      </summary>
      <div className="stack" style={{ paddingTop: "0.75rem" }}>
        <p className="small">{st.detail}</p>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Dimension</th>
                <th>Value</th>
                <th>How</th>
                <th>Basis</th>
              </tr>
            </thead>
            <tbody>
              {ins.map((i) => (
                <tr key={i.dimension} data-testid="creative-dna-insight" data-status={i.status}>
                  <th>{i.dimension.replace(/_/g, " ")}</th>
                  <td>{i.value === NOT_REPORTED ? <span className="muted">{NOT_REPORTED}</span> : i.value.replace(/_/g, " ")}</td>
                  <td className="small">{i.status.replace(/_/g, " ")}</td>
                  <td className="small muted">{i.basis}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <dl className="kv">
          <Field label="Source">
            <code>{txt(p.source_id)}</code> · platform {txt(prov.platform)} · observed {txt(prov.observed_on)}
          </Field>
          <Field label="Fields used">{Array.isArray(prov.fields_used) && prov.fields_used.length ? prov.fields_used.map(txt).join(", ") : "none"}</Field>
          <Field label="Stored">{txt(prov.stored)}</Field>
          <Field label="Copy check">{typeof p.text_fingerprint_size === "number" ? `${p.text_fingerprint_size} salted shingle hashes (never text)` : NOT_REPORTED}</Field>
          <Field label="Analysis digest">
            <code>{txt(p.analysis_sha256)}</code>
          </Field>
        </dl>
      </div>
    </details>
  );
}

function Analyze({ brand, onAnalyzed }: { brand: string; onAnalyzed: () => void }) {
  const id = useId();
  const [limit, setLimit] = useState(40);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<CreativeLabDnaAnalyzeOut | null>(null);
  const [key, setKey] = useState(newKey);
  async function run() {
    setBusy(true);
    setError(null);
    try {
      const r = await creativeLabApi.dnaAnalyze(brand, limit, key);
      setResult(r);
      setKey(newKey());
      onAnalyzed();
    } catch (e) {
      setError(errText(e));
      setKey(newKey());
    } finally {
      setBusy(false);
    }
  }
  return (
    <Card title="Analyze eligible references" sub="Stored references of this brand with a permission basis and no revocation. Stored metadata only: nothing is fetched." testId="creative-dna-analyze">
      <div className="row" style={{ alignItems: "flex-end" }}>
        <div className="field" style={{ width: 160 }}>
          <label htmlFor={`${id}-limit`}>References (max)</label>
          <input id={`${id}-limit`} className="input" type="number" min={1} max={200} value={limit} onChange={(e) => setLimit(Number(e.target.value) || 1)} />
        </div>
        <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={run} data-testid="creative-dna-analyze-run">
          <Icon name="search" size={14} /> {busy ? "Analyzing…" : "Analyze"}
        </button>
      </div>
      {error ? <Notice tone="bad">Analysis refused or failed: {error}</Notice> : null}
      {result ? (
        <div className="notice ok" data-testid="creative-dna-analyze-result">
          <Icon name="check" size={16} />
          <div className="stack" style={{ gap: "0.3rem" }}>
            <span>
              {result.references} reference(s) read: {result.stored.length} profile(s) stored, {result.existing.length} unchanged, {result.ineligible.length} ineligible (fetch: {result.fetch}).
            </span>
            {result.ineligible.length ? (
              <TextList items={result.ineligible.map((x) => `${txt(x.reference_id)}: ${Array.isArray(x.reasons) ? x.reasons.map(txt).join(", ") : NOT_REPORTED}`)} />
            ) : null}
          </div>
        </div>
      ) : null}
    </Card>
  );
}
