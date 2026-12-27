import { SyntheticLabel } from "../SyntheticLabel";
import { humanize, shortId } from "../../lib/format";
import { useClientAudience } from "../../lib/use-audience";

/** W10 static image / carousel package as returned by the Central Brain (specifications only). */
export type CreativeMedia = {
  kind: "static_creative";
  format?: string | null;
  format_note?: string;
  profile?: string | null;
  delivery?: string | null;
  canvas?: string | null;
  palette?: Record<string, string>;
  palette_from_brand?: boolean;
  brand_notes?: string[];
  typeface?: string | null;
  typeface_license?: string | null;
  slides?: { slide_no: number; role: string; index_label?: string | null; headline: string; body: string; footer: string; alt_text: string }[];
  selected_version?: string | null;
  versions?: { version_id: string; label: string; background: string; min_contrast: number; contrast_ok: boolean }[];
  image_prompts?: { prompt_id: string; slide_no: number; prompt: string; status: string; executed: boolean }[];
  assets?: { slide_no: number; file_name: string; spec_sha256: string; status: string }[];
  previews?: Preview[];
  qa_decision?: string | null;
  qa_checks?: Record<string, boolean>;
  field_availability?: Record<string, string>;
  rendered?: boolean;
};

type Preview = {
  slide_no: number;
  background: string;
  elements: { role: string; box: { x: number; y: number; w: number; h: number }; text?: string | null; color?: string | null; font_px?: number | null }[];
};

export function isCreativeMedia(m: unknown): m is CreativeMedia {
  return !!m && typeof m === "object" && (m as { kind?: unknown }).kind === "static_creative";
}

const CANVAS = 1080;
const PREVIEW = 220;

/** Draws the layout spec as a wireframe: boxes, text and colours from the spec. It is not an image render. */
function Wireframe({ p }: { p: Preview }) {
  const k = PREVIEW / CANVAS;
  return (
    <figure style={{ margin: 0 }} data-testid="creative-wireframe">
      <div
        role="img"
        aria-label={`Layout wireframe of image ${p.slide_no} built from the specification`}
        style={{ position: "relative", width: PREVIEW, height: PREVIEW, background: p.background, border: "1px solid var(--border)", borderRadius: 6, overflow: "hidden" }}
      >
        {p.elements.map((e, i) => (
          <div
            key={i}
            style={{
              position: "absolute",
              left: e.box.x * k,
              top: e.box.y * k,
              width: e.box.w * k,
              height: e.box.h * k,
              color: e.color ?? undefined,
              fontSize: e.font_px ? Math.max(5, e.font_px * k) : undefined,
              fontWeight: e.role === "headline" ? 700 : 400,
              lineHeight: 1.25,
              overflow: "hidden",
              border: e.role === "illustration" ? `1px dashed ${e.color ?? "currentColor"}` : undefined,
              borderRadius: e.role === "illustration" ? 4 : undefined,
              display: e.role === "illustration" ? "flex" : undefined,
              alignItems: "center",
              justifyContent: "center",
            }}
          >
            {e.role === "illustration" ? <span style={{ fontSize: 7, color: e.color ?? undefined }}>illustration slot</span> : e.text}
          </div>
        ))}
      </div>
      <figcaption className="small muted" style={{ marginTop: 4 }}>Image {p.slide_no} · only the layout</figcaption>
    </figure>
  );
}

export function CreativePackage({ media }: { media: CreativeMedia }) {
  const client = useClientAudience(); // names of files, versions and prompts are for the team
  const prompts = media.image_prompts ?? [];
  const failedChecks = Object.entries(media.qa_checks ?? {}).filter(([, ok]) => !ok).map(([k]) => k);
  return (
    <div data-testid="creative-package">
      <div className="row" style={{ marginBottom: "0.4rem" }}>
        <span className="field-label">
          Pictures and their texts · {humanize(media.format ?? "creative")} · a plan, no picture was made
        </span>
        <SyntheticLabel />
      </div>
      <p className="small muted" data-testid="creative-not-rendered">
        {client ? "No picture was made." : media.format_note ?? "No image was rendered, generated or exported."} The drawings below only show where the texts and
        the picture go. A person looks at the real pictures before anything is published.
      </p>
      <div className="grid grid-2 mt-1">
        <ul className="small stack" style={{ gap: "0.25rem", listStyle: "none", padding: 0, margin: 0 }}>
          {client ? null : <li>Profile <span className="mono">{media.profile ?? "—"}</span> · {media.canvas ?? "—"}</li>}
          {client ? null : <li>Delivery: {media.delivery ?? "—"}</li>}
          <li hidden={client}>
            Design version <span className="mono">{media.selected_version ?? "—"}</span> · accessibility QA {media.qa_decision ?? "—"}
            {failedChecks.length > 0 ? ` (failing: ${failedChecks.join(", ")})` : ""}
          </li>
          <li>
            Colours {media.palette_from_brand ? "of the brand" : "of a neutral test look, not approved by the brand"} ·{" "}
            {Object.entries(media.palette ?? {}).map(([role, hex]) => (
              <span key={role} title={`${role} ${hex}`} style={{ display: "inline-block", width: 12, height: 12, background: hex, border: "1px solid var(--border)", marginRight: 3, verticalAlign: "middle" }} />
            ))}
          </li>
          <li>Typeface {media.typeface ?? "—"} · licence {media.typeface_license ?? "—"}</li>
        </ul>
        <ul className="small stack" style={{ gap: "0.25rem", listStyle: "none", padding: 0, margin: 0 }}>
          {(client ? [] : Object.entries(media.field_availability ?? {})).map(([k, v]) => (
            <li key={k}>
              {humanize(k)}: <span className="mono">{v}</span>
            </li>
          ))}
        </ul>
      </div>
      <div className="row mt-1" style={{ flexWrap: "wrap", gap: "0.75rem", alignItems: "flex-start" }} data-testid="creative-previews">
        {(media.previews ?? []).map((p) => <Wireframe key={p.slide_no} p={p} />)}
      </div>
      <details className="mt-1">
        <summary className="small muted" style={{ cursor: "pointer" }}>Texts and descriptions of the pictures ({media.slides?.length ?? 0})</summary>
        <ol className="small stack mt-1" data-testid="creative-slides">
          {(media.slides ?? []).map((s) => (
            <li key={s.slide_no}>
              <strong>{s.index_label ?? "single"} · {s.headline}</strong> — {s.body}
              {s.footer ? <span className="muted"> · {s.footer}</span> : null}
              <div className="muted">Alt text: {s.alt_text}</div>
            </li>
          ))}
        </ol>
      </details>
      <details className="mt-1">
        <summary className="small muted" style={{ cursor: "pointer" }}>What each picture should show ({prompts.length}) · not made yet</summary>
        <ul className="small stack mt-1" data-testid="creative-prompts">
          {prompts.map((p) => (
            <li key={p.prompt_id}>
              {client ? null : <><span className="mono">{p.prompt_id}</span> · </>}Picture {p.slide_no}, {p.executed ? "made" : "not made yet"}: {p.prompt}
            </li>
          ))}
        </ul>
      </details>
      <details className="mt-1" hidden={client}>
        <summary className="small muted" style={{ cursor: "pointer" }}>Asset specifications ({media.assets?.length ?? 0})</summary>
        <ul className="small stack mt-1">
          {(media.assets ?? []).map((a) => (
            <li key={a.file_name}>
              <span className="mono">{a.file_name}</span> · {humanize(a.status)} · spec <span className="mono">{shortId(a.spec_sha256, 16)}</span>
            </li>
          ))}
        </ul>
      </details>
    </div>
  );
}
