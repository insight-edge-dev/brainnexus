"use client";

/**
 * Final mission FM-6: read-only media governance on /media — brand templates (GET /sandbox/v1/creative/templates),
 * retention policy (GET /sandbox/v1/creative/retention) and the local renderer's capabilities and licence class
 * (GET /sandbox/v1/creative/renderer/capabilities). Display only: templates are never approved by code
 * (approval_by_code NEVER), nothing is physically deleted by code, and the FFmpeg licence decision stays PENDING_OWNER.
 */
import { useCallback } from "react";
import type { ApiMode } from "../../lib/mode";
import type { RendererCapabilitiesResponse, RetentionPolicyResponse, TemplatesResponse } from "../../contracts/generated";
import { optionalGet, type Optional } from "../../lib/optional";
import { useSandbox } from "../../lib/use-sandbox";
import { humanize } from "../../lib/format";
import { ConnectionError } from "../ConnectionError";
import { ForTechnicians } from "../m45/StoredReason";
import { LoadingState, Notice, StatusBadge } from "../ui/primitives";

export const mediaCatalogApi = {
  templates: (brandId: string) => optionalGet<TemplatesResponse>(`creative/templates?${new URLSearchParams({ brand_id: brandId })}`, "creative templates"),
  retention: (brandId: string) => optionalGet<RetentionPolicyResponse>(`creative/retention?${new URLSearchParams({ brand_id: brandId })}`, "retention policy"),
  capabilities: () => optionalGet<RendererCapabilitiesResponse>("creative/renderer/capabilities", "renderer capabilities"),
};

function Section<T>({ title, testId, mode, load, children }: { title: string; testId: string; mode: ApiMode; load: () => Promise<Optional<T>>; children: (d: T) => React.ReactNode }) {
  const s = useSandbox<Optional<T>>(mode, load);
  let body: React.ReactNode;
  if (mode === "offline-demo") body = <p className="muted">Read from the system; not available in Offline Demo Mode.</p>;
  else if (s.state.status === "error" && s.state.error) body = <ConnectionError error={s.state.error} onRetry={s.retry} />;
  else if (!s.state.data) body = <LoadingState label={`Loading ${title.toLowerCase()}…`} rows={1} />;
  else if (!s.state.data.available) body = <Notice tone="warn">Not available: {s.state.data.reason}.</Notice>;
  else body = children(s.state.data.data);
  return (
    <div className="stack" data-testid={testId}>
      <h3 style={{ margin: 0 }}>{title}</h3>
      {body}
    </div>
  );
}

function Templates({ t }: { t: TemplatesResponse }) {
  return (
    <>
      {t.load_errors.length > 0 && <Notice tone="warn">Template load problems: {t.load_errors.join("; ")}</Notice>}
      <div className="table-wrap">
        <table className="table" data-testid="media-templates">
          <thead>
            <tr>
              <th scope="col">Template</th>
              <th scope="col">Status</th>
              <th scope="col">Font</th>
              <th scope="col">Problems</th>
            </tr>
          </thead>
          <tbody>
            {t.items.map((x) => (
              <tr key={x.template_id} data-testid="media-template" data-status={x.status}>
                <th scope="row">
                  {x.label} {x.template_id === t.default_template_id && <span className="badge">default</span>}
                </th>
                <td>
                  <StatusBadge value={x.status} label={humanize(x.status)} />
                </td>
                <td className="small">
                  {x.font_family} · licence {x.font_licence} · file {x.font_file_verified ? "verified" : "not verified"}
                </td>
                <td className="small">{x.problems?.length ? x.problems.join("; ") : "none"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted small">Templates are never approved by code; brand approval needs a human record.</p>
    </>
  );
}

function Retention({ r }: { r: RetentionPolicyResponse }) {
  const p = r.policy;
  const d = (v?: number) => (v === undefined ? "not reported" : `${v} days`);
  return (
    <div className="stack">
      {r.policy_errors.length > 0 && <Notice tone="warn">Policy problems: {r.policy_errors.join("; ")}</Notice>}
      <p className="small" data-testid="media-retention">
        Test {d(p.synthetic_days)} · provider-generated {d(p.provider_generated_days)} · other {d(p.other_days)} · source {p.source ?? "not reported"} · physical delete{" "}
        {r.physical_delete === "NEVER_BY_CODE" ? "never by code (a human purges)" : "not reported"}
      </p>
    </div>
  );
}

function Capabilities({ c }: { c: RendererCapabilitiesResponse }) {
  const k = c.capabilities;
  if (k.status !== "AVAILABLE")
    return (
      <div className="small stack" data-testid="media-renderer-caps" data-status={k.status}>
        <p style={{ margin: 0 }}>
          {k.path_source === "BN_FFMPEG_PATH" ? "The program for film and sound is set up here, but it cannot be used." : "The program for film and sound is not part of this service. That is intended."} Films and sound are put
          together by the media service.
        </p>
        <p style={{ margin: 0 }}>New speech that arrives here is stored, but its length is not measured and its subtitles are not timed.</p>
        <ForTechnicians text={k.reason} />
      </div>
    );
  return (
    <p className="small" data-testid="media-renderer-caps" data-status={k.status}>
      <StatusBadge value={k.status} /> {k.reason} · source {k.path_source} · version {k.version ?? "not reported"} · H.264 {k.selected_h264_encoder ?? "none"} · licence class {k.licence_class ?? "UNKNOWN"}
      {c.owner_decision === "PENDING_OWNER" ? " · licence not decided yet" : ""}
      {c.production_image_ffmpeg === "NOT_INCLUDED" ? " · not included in the production image" : ""}
    </p>
  );
}

export function MediaCatalog({ mode, brand }: { mode: ApiMode; brand: string }) {
  const lt = useCallback(() => mediaCatalogApi.templates(brand), [brand]);
  const lr = useCallback(() => mediaCatalogApi.retention(brand), [brand]);
  return (
    <section className="card" data-testid="media-catalog">
      <div className="card-head">
        <div>
          <h2>Templates, retention &amp; renderer</h2>
          <p>What the program that draws pictures and videos may use and keep. This list can only be read.</p>
        </div>
      </div>
      <div className="card-body stack">
        <Section key={`t-${brand}`} title="Brand templates" testId="media-templates-state" mode={mode} load={lt}>
          {(t) => <Templates t={t} />}
        </Section>
        <Section key={`r-${brand}`} title="Retention policy" testId="media-retention-state" mode={mode} load={lr}>
          {(r) => <Retention r={r} />}
        </Section>
        <Section title="Renderer capabilities" testId="media-caps-state" mode={mode} load={mediaCatalogApi.capabilities}>
          {(c) => <Capabilities c={c} />}
        </Section>
      </div>
    </section>
  );
}
