"use client";

/**
 * The brand's logo (Mission 45, PROPOSED beyond RC4). It is uploaded with the confirmation of the right to use it, cleaned and
 * measured by the backend, and stands on new pieces in place of the written name after somebody approved it. `BrandLogo` loads
 * its own data, so that any page of a brand can show it; `LogoSection` takes what the reference library has loaded already.
 */
import { useCallback, useId, useState, type FormEvent } from "react";
import { assetPreviewUrl } from "../../lib/creative-client";
import type { ApiMode } from "../../lib/mode";
import { GROUNDS, LOGO_RIGHTS, MAX_LOGO_BYTES, logoMissing, referencesApi, type LogoVariant, type ReferenceIn, type ReferenceOut, type ReferencesOut } from "../../lib/references-client";
import { useSandbox } from "../../lib/use-sandbox";
import { errText, newKey, usePropertyLimit, WHOLE_BRAND } from "../forms/shared";
import { SectionGate } from "../m41/common";
import { StateTag } from "../ui/kit";
import { Notice } from "../ui/primitives";
import { Decide } from "./reference-actions";

export function BrandLogo({ mode, brand }: { mode: ApiMode; brand: string }) {
  const load = useCallback(() => referencesApi.list(brand), [brand]);
  const list = useSandbox<ReferencesOut>(mode, load);
  return (
    <SectionGate state={list.state} retry={list.retry} what="The logo" testId="logo-state" rows={2}>
      {(d) => <LogoSection key={brand} brand={brand} d={d} changed={list.refresh} />}
    </SectionGate>
  );
}

export function LogoSection({ brand, d: read, changed }: { brand: string; d: ReferencesOut; changed: () => void }) {
  const id = useId();
  const limit = usePropertyLimit("connected-sandbox", WHOLE_BRAND);
  const d = limit ? { ...read, may_add: false, may_decide: false } : read;
  const all = d.items.filter((r) => r.kind === "logo" && r.verdict !== "rejected");
  const used = all.filter((r) => r.guides);
  return (
    <section className="card card-pad stack" aria-labelledby={`${id}-h`} data-testid="brand-logo">
      <h2 id={`${id}-h`}>Logo</h2>
      <p className="small muted" style={{ margin: 0 }} data-testid="logo-now">
        {used.length ? "New pieces carry this logo. Where it could not be read, it stands on a small plate. Its colours and shape are never changed." : "No approved logo: new pieces carry the written name of the brand."}
      </p>
      {all.length ? (
        <ul className="list" style={{ display: "grid", gap: "1rem", gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 18rem), 1fr))" }}>
          {all.map((r) => (
            <LogoItem key={r.reference_id} r={r} d={d} brand={brand} changed={changed} />
          ))}
        </ul>
      ) : null}
      {d.may_add || d.may_decide ? <LogoForm brand={brand} added={changed} again={all.length > 0} /> : <Notice>{limit ?? "Uploading the logo needs the editor, publisher or administrator role of this client's team."}</Notice>}
    </section>
  );
}

function LogoItem({ r, d, brand, changed }: { r: ReferenceOut; d: ReferencesOut; brand: string; changed: () => void }) {
  const src = r.asset_sha256 ? assetPreviewUrl(brand, r.asset_sha256) : null;
  const m = (r.measured.logo ?? {}) as { transparent?: boolean; reads_on?: Record<string, boolean>; width?: number; height?: number };
  return (
    <li className="stack" data-testid="logo-item" data-verdict={r.verdict} style={{ alignContent: "start" }}>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", borderRadius: 8, overflow: "hidden", border: "1px solid var(--border)" }}>
        {(["#0b1118", "#ffffff"] as const).map((ground) => (
          <div key={ground} style={{ background: ground, height: 96, padding: 14, display: "grid", placeItems: "center", minWidth: 0 }}>
            {src ? (
              // eslint-disable-next-line @next/next/no-img-element -- authorized same-origin preview bytes, not a static asset
              <img src={src} alt={`${r.title} on a ${ground === "#ffffff" ? "light" : "dark"} page`} style={{ maxWidth: "100%", maxHeight: 68, objectFit: "contain" }} />
            ) : null}
          </div>
        ))}
      </div>
      <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap" }}>
        <strong>{GROUNDS[r.variant as LogoVariant] ?? r.variant}</strong>
        <StateTag state={r.verdict === "approved" ? "approved" : "waiting"} />
      </div>
      <p className="small muted" style={{ margin: 0 }}>
        {m.width} × {m.height} px, {m.transparent ? "transparent ground" : "with a ground of its own"}. Readable on: {[m.reads_on?.dark ? "dark" : "", m.reads_on?.light ? "light" : ""].filter(Boolean).join(" and ") || "neither, it always gets a plate"}.
        {r.guides ? "" : ` Not used: ${r.guides_not_because}.`}
      </p>
      <Decide r={r} d={d} brand={brand} changed={changed} />
    </li>
  );
}

function LogoForm({ brand, added, again }: { brand: string; added: () => void; again: boolean }) {
  const id = useId();
  const [file, setFile] = useState<File | null>(null);
  const [variant, setVariant] = useState<LogoVariant>("any");
  const [rights, setRights] = useState<ReferenceIn["rights"]>("own");
  const [note, setNote] = useState("");
  const [until, setUntil] = useState("");
  const [sure, setSure] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [round, setRound] = useState(0); // empties the file field after a stored logo
  const why = logoMissing({ file: !!file, size: file?.size ?? 0, rights, note, sure });
  async function send(e: FormEvent) {
    e.preventDefault();
    if (why || busy || !file) return;
    setBusy(true);
    setError(null);
    setDone(false);
    try {
      await referencesApi.addLogo(brand, file, { variant, rights, note: note.trim(), until }, newKey());
      setDone(true);
      setFile(null);
      setSure(false);
      setRound((n) => n + 1);
      added();
    } catch (x) {
      setError(errText(x));
    } finally {
      setBusy(false);
    }
  }
  return (
    <details open={!again} data-testid="logo-form">
      <summary>{again ? "Upload another version" : "Upload the logo"}</summary>
      <form className="stack" onSubmit={send} style={{ paddingTop: "0.8rem" }} aria-label="Upload the logo">
        <div style={{ display: "grid", gap: "0.8rem", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 14rem), 1fr))" }}>
          <div className="field">
            <label htmlFor={`${id}-file`}>Logo (PNG, SVG or JPEG, at most {MAX_LOGO_BYTES / 1024 / 1024} MB)</label>
            <input key={round} id={`${id}-file`} className="input" type="file" accept="image/png,image/jpeg,image/svg+xml,.svg" onChange={(e) => (setFile(e.target.files?.[0] ?? null), setDone(false))} />
          </div>
          <div className="field">
            <label htmlFor={`${id}-ground`}>This version is for</label>
            <select id={`${id}-ground`} className="select" value={variant} onChange={(e) => setVariant(e.target.value as LogoVariant)}>
              {Object.entries(GROUNDS).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor={`${id}-rights`}>Right to use the logo</label>
            <select id={`${id}-rights`} className="select" value={rights} onChange={(e) => setRights(e.target.value as ReferenceIn["rights"])}>
              {Object.entries(LOGO_RIGHTS).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          </div>
          {rights !== "own" ? (
            <>
              <div className="field">
                <label htmlFor={`${id}-note`}>Which licence, or whose permission</label>
                <input id={`${id}-note`} className="input" value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor={`${id}-until`}>The logo may be used until</label>
                <input id={`${id}-until`} className="input" type="date" value={until} onChange={(e) => setUntil(e.target.value)} />
              </div>
            </>
          ) : null}
        </div>
        <label className="row" style={{ alignItems: "flex-start" }}>
          <input type="checkbox" checked={sure} onChange={(e) => setSure(e.target.checked)} /> <span>I confirm that this brand may use the logo on its pieces.</span>
        </label>
        <div className="row" style={{ flexWrap: "wrap" }}>
          <button type="submit" className="btn btn-primary" disabled={!!why || busy} data-testid="logo-send">
            {busy ? "Cleaning and measuring…" : "Store the logo"}
          </button>
          {why ? <span className="small muted">{why}</span> : null}
        </div>
        {error ? <Notice tone="bad">Not stored: {error}</Notice> : null}
        {done ? <Notice tone="ok">The logo is stored. New pieces carry it after somebody with the approver role has approved it.</Notice> : null}
      </form>
    </details>
  );
}
