"use client";

/**
 * Final mission FM-6 (pass 2): /media tools over fm-4's remaining creative operations (composition, transform, W06/W10
 * render, thumbnail compose/concepts, subtitles + sync, encoding/audio QA with loudness, localization, audio clearance,
 * delivery encode, retention sweep/expire), the delivery codec profiles and a raw asset upload. Each run shows what the
 * backend returned: status/reason, capability runs (role, capability, runtime, evidence), loudness, rendered assets with
 * Range-seekable players. Everything is local, synthetic and publish BLOCKED. Disabled offline.
 */
import { useId, useState } from "react";
import type { CapabilityRun, DeliveryApiResponse, MediaCapabilityResponse, ProfilesReport, RenderBundle, RenderedAsset } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import type { Optional } from "../../lib/optional";
import { MAX_UPLOAD_BYTES, MEDIA_OPS, mediaToolsApi, placeholderErrors, readLoudness, resultKind } from "../../lib/media-tools";
import { parseObject } from "../../lib/platforms-client";
import { formatInt, humanize, shortId } from "../../lib/format";
import { NOT_REPORTED } from "../../lib/reported";
import { useSandbox } from "../../lib/use-sandbox";
import { errText, newKey, usePropertyLimit, WHOLE_BRAND } from "../forms/shared";
import { SyntheticLabel } from "../SyntheticLabel";
import { Notice, StatusBadge } from "../ui/primitives";
import { RenderResult, RenderedItem } from "./MediaRender";

function Runs({ runs }: { runs: CapabilityRun[] }) {
  if (!runs.length) return null;
  return (
    <div className="table-wrap">
      <table className="table" data-testid="media-tool-runs">
        <caption>Capability runs (Central Brain step engine)</caption>
        <thead>
          <tr>
            <th scope="col">Role / capability</th>
            <th scope="col">Status</th>
            <th scope="col">Runtime / evidence</th>
            <th scope="col">Loudness / notes</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((r, i) => {
            const l = readLoudness(r);
            return (
              <tr key={`${r.capability_id}-${i}`} data-testid="media-tool-run" data-status={r.status}>
                <th scope="row">
                  <code>{r.role_id}</code> / <code>{r.capability_id}</code> · {r.workflow_id}
                </th>
                <td>
                  <StatusBadge value={r.status} />
                  {r.failure_class ? <div className="cell-sub">{r.failure_class}</div> : null}
                  {r.error ? <div className="cell-sub">{r.error}</div> : null}
                </td>
                <td className="small">
                  {r.runtime}
                  {r.execution_id ? ` · execution ${shortId(r.execution_id)}` : ""}
                  {r.evidence_id ? ` · evidence ${shortId(r.evidence_id)}` : ""}
                  {r.evidence_digest ? ` (${shortId(r.evidence_digest)})` : ""}
                  {r.evidence_synthetic ? " · test data" : ""}
                  {r.tools_used.length ? ` · tools ${r.tools_used.join(", ")}` : ""}
                </td>
                <td className="small" data-testid="media-tool-loudness">
                  {l
                    ? `Integrated ${l.integrated_lufs ?? "n/a"} LUFS (target ${l.target_lufs ?? "n/a"}, ${l.target_status ?? "target not reported"}) · range ${l.loudness_range_lu ?? "n/a"} LU · true peak ${l.true_peak_dbtp ?? "n/a"} dBTP · within target ${l.within_target === null ? "not measurable" : String(l.within_target)}${l.findings.length ? ` · ${l.findings.join("; ")}` : ""}`
                    : "Loudness not measured"}
                  {r.warnings.length ? <div className="cell-sub">{r.warnings.join("; ")}</div> : null}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Assets({ items, brand }: { items: RenderedAsset[] | undefined; brand: string }) {
  if (!items?.length) return null;
  return (
    <ul className="stack" style={{ listStyle: "none", padding: 0 }}>
      {items.map((a) => (
        <RenderedItem key={a.asset_sha256} a={a} brand={brand} />
      ))}
    </ul>
  );
}

function Result({ r, brand }: { r: Record<string, unknown>; brand: string }) {
  const k = resultKind(r);
  const list = (v: unknown) => (Array.isArray(v) ? v.map(String) : []);
  if (k === "bundle") return <RenderResult r={r as unknown as RenderBundle} brand={brand} />;
  if (k === "capability") {
    const c = r as unknown as MediaCapabilityResponse;
    return (
      <div className="stack" data-testid="media-tool-result" data-kind="capability" data-status={c.status}>
        <p className="small" style={{ margin: 0 }}>
          <StatusBadge value={c.status} /> {humanize(c.capability)} · {c.workflow_id} · {c.reason} · approval effect {c.approval_effect ?? NOT_REPORTED} · publish {c.publish ?? NOT_REPORTED}
        </p>
        <Runs runs={c.runs} />
        <Assets items={c.assets} brand={brand} />
      </div>
    );
  }
  if (k === "delivery") {
    const d = r as unknown as DeliveryApiResponse;
    return (
      <div className="stack" data-testid="media-tool-result" data-kind="delivery" data-status={d.status}>
        <p className="small" style={{ margin: 0 }}>
          <StatusBadge value={d.status} /> {d.reason}
          {d.profile ? ` · ${d.profile.profile_id} (${d.profile.video_codec}/${d.profile.audio_codec}, licence ${d.profile.licence_decision ?? "not decided yet"})` : ""}
        </p>
        {d.asset && <Assets items={[d.asset]} brand={brand} />}
      </div>
    );
  }
  if (k === "subtitles") {
    return (
      <div className="stack" data-testid="media-tool-result" data-kind="subtitles">
        <p className="small" style={{ margin: 0 }}>
          {Array.isArray(r.cues) ? r.cues.length : 0} cue(s) · speech recognized {String(r.speech_recognized)} · machine translated {String(r.machine_translated)}
          {list(r.errors).length ? ` · errors: ${list(r.errors).join("; ")}` : ""}
        </p>
        <pre className="small" style={{ maxHeight: 200, overflow: "auto" }}>{String(r.srt ?? "")}</pre>
      </div>
    );
  }
  if (k === "sync") {
    return (
      <p className="small" data-testid="media-tool-result" data-kind="sync">
        In sync: <strong>{String(r.in_sync)}</strong> · {String(r.cues)} cue(s) · last cue ends {String(r.last_cue_end_ms)} ms of {String(r.media_duration_ms)} ms · max drift {String(r.max_start_drift_ms)} ms (tolerance {String(r.tolerance_ms)}) · {String(r.method)}
        {list(r.errors).length ? ` · errors: ${list(r.errors).join("; ")}` : ""}
        {list(r.readability_warnings).length ? ` · readability: ${list(r.readability_warnings).join("; ")}` : ""}
      </p>
    );
  }
  if (k === "composition") {
    const svg = typeof r.preview_svg === "string" ? r.preview_svg : "";
    const href = svg ? URL.createObjectURL(new Blob([svg], { type: "application/octet-stream" })) : null;
    return (
      <div className="stack" data-testid="media-tool-result" data-kind="composition">
        <p className="small" style={{ margin: 0 }}>
          Pacing: {Object.entries((r.pacing as Record<string, unknown>) ?? {}).map(([a, b]) => `${a} ${typeof b === "object" ? JSON.stringify(b).slice(0, 80) : String(b)}`).join(" · ") || "not reported"}
        </p>
        <p className="small" style={{ margin: 0 }}>
          Manifest fields: {Object.keys((r.manifest as Record<string, unknown>) ?? {}).join(", ") || "none"}. {href && (
            <a href={href} download="composition-preview.svg">
              Download preview (SVG, never rendered inline)
            </a>
          )}
        </p>
      </div>
    );
  }
  if (k === "transform") {
    return (
      <p className="small" data-testid="media-tool-result" data-kind="transform">
        Profile {String(r.profile_id)} ({String(r.profile_status)}) · {list(r.notes).join("; ") || "no notes"}
      </p>
    );
  }
  if (k === "sweep") {
    return (
      <p className="small" data-testid="media-tool-result" data-kind="sweep">
        Expired {String(r.expired)}
        {"purge_requested" in r ? ` · purge requested ${list(r.purge_requested).length} · purge needs a human request ${list(r.purge_needs_human_request).length} · physical delete ${String(r.physical_delete)}` : ""}
      </p>
    );
  }
  return (
    <p className="small" data-testid="media-tool-result" data-kind="other">
      Response fields: {Object.keys(r).join(", ")}
    </p>
  );
}

function Upload({ brand, offline }: { brand: string; offline: boolean }) {
  const id = useId();
  const [file, setFile] = useState<File | null>(null);
  const [label, setLabel] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const tooBig = !!file && file.size > MAX_UPLOAD_BYTES;
  if (offline)
    return (
      <p className="small muted" data-testid="media-upload-offline">
        Files cannot be uploaded in the offline demonstration.
      </p>
    );
  async function submit() {
    if (!file) return;
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      const r = await mediaToolsApi.upload(brand, label.trim(), file, newKey());
      setDone(`Stored ${String(r.sha256 ?? "").slice(0, 12)}… (${formatInt(Number(r.byte_size ?? 0))} bytes)${r.duplicate ? " — already in the store" : ""}; provenance manual upload; rights are checked before any use.`);
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="stack" data-testid="media-upload">
      <div className="grid grid-2">
        <div className="field">
          <label htmlFor={`${id}-f`}>Upload an asset (max 64 MiB)</label>
          <input id={`${id}-f`} type="file" className="input" onChange={(e) => setFile(e.target.files?.[0] ?? null)} disabled={offline} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-l`}>Label</label>
          <input id={`${id}-l`} className="input" maxLength={200} value={label} onChange={(e) => setLabel(e.target.value)} />
        </div>
      </div>
      <div className="btn-row">
        <button type="button" className="btn" disabled={offline || busy || !file || tooBig || !brand} onClick={submit} data-testid="media-upload-submit">
          {busy ? "Uploading…" : "Upload to the brand store"}
        </button>
      </div>
      {offline && <p className="small muted">Files cannot be uploaded in the offline demonstration.</p>}
      {tooBig && <p className="small muted">The file is larger than 64 MiB.</p>}
      {error && <Notice tone="bad">{error}</Notice>}
      {done && <Notice tone="ok">{done}</Notice>}
    </div>
  );
}

function Profiles({ mode }: { mode: ApiMode }) {
  const s = useSandbox<Optional<ProfilesReport>>(mode, mediaToolsApi.deliveryProfiles);
  if (mode === "offline-demo") return null;
  if (!s.state.data) return null;
  if (!s.state.data.available) return <p className="small muted">Delivery profiles not available: {s.state.data.reason}.</p>;
  const p = s.state.data.data;
  return (
    <p className="small" data-testid="media-delivery-profiles">
      Delivery codec profiles ({p.env ?? "BN_MEDIA_VIDEO_CODEC"} = {p.configured}, {p.configured_valid ? "valid" : "invalid"}; owner decision {p.owner_decision ?? "PENDING_OWNER"}):{" "}
      {p.profiles.map((x) => `${x.profile.profile_id} ${x.available ? "available" : "unavailable"}${x.selected_default ? " (default)" : ""} — ${x.reason}`).join(" · ")}
    </p>
  );
}

export function MediaTools({ mode, brand }: { mode: ApiMode; brand: string }) {
  const id = useId();
  const offline = mode === "offline-demo";
  const [opId, setOpId] = useState(MEDIA_OPS[0].id);
  const op = MEDIA_OPS.find((o) => o.id === opId) ?? MEDIA_OPS[0];
  const [raw, setRaw] = useState(() => JSON.stringify(op.sample(brand), null, 2));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<Record<string, unknown> | null>(null);
  const parsed = parseObject(raw, "Request");
  const limited = usePropertyLimit(mode, WHOLE_BRAND);
  const limit = op.id === "sweep" || op.id === "expire" ? limited : null;
  const errors = [...(parsed.ok ? [] : [parsed.error]), ...placeholderErrors(raw)];
  function pick(next: string) {
    const o = MEDIA_OPS.find((x) => x.id === next) ?? MEDIA_OPS[0];
    setOpId(o.id);
    setRaw(JSON.stringify(o.sample(brand), null, 2));
    setResult(null);
    setError(null);
  }
  async function submit() {
    if (!parsed.ok) return;
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      setResult(await mediaToolsApi.run(op, parsed.value, newKey()));
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="card" data-testid="media-tools">
      <div className="card-head">
        <div>
          <h2>
            Media tools <SyntheticLabel />
          </h2>
          <p>Composition, subtitles, QA with loudness, localization, clearance, delivery encodes and retention. Local renderer only; every output is publish BLOCKED.</p>
        </div>
      </div>
      <div className="card-body stack">
        <Profiles mode={mode} />
        <div className="grid grid-2">
          <div className="field">
            <label htmlFor={`${id}-op`}>Operation</label>
            <select id={`${id}-op`} className="select" value={opId} onChange={(e) => pick(e.target.value)} data-testid="media-tool-op">
              {MEDIA_OPS.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.label}
                </option>
              ))}
            </select>
            <p className="small muted" data-testid="media-tool-note">
              {op.note}
            </p>
          </div>
          <div className="field">
            <label htmlFor={`${id}-b`}>Order (for technicians; it is checked again)</label>
            <textarea id={`${id}-b`} className="input mono" rows={8} value={raw} onChange={(e) => setRaw(e.target.value)} data-testid="media-tool-body" />
          </div>
        </div>
        {errors.length > 0 && (
          <ul className="muted small" data-testid="media-tool-errors">
            {errors.map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
        )}
        <div className="btn-row">
          <button type="button" className="btn btn-primary" disabled={offline || busy || !!limit || errors.length > 0} onClick={submit} data-testid="media-tool-run">
            {busy ? "Running…" : "Run"}
          </button>
        </div>
        {limit && <p className="small muted" data-testid="media-tool-limit">{limit}</p>}
        {offline && (
          <p className="small muted" data-testid="media-tool-offline">
            This is not possible in the offline demonstration; the order can still be edited.
          </p>
        )}
        {error && <Notice tone="bad">{error}</Notice>}
        {result && <Result r={result} brand={brand} />}
        <Upload brand={brand} offline={offline} />
      </div>
    </section>
  );
}
