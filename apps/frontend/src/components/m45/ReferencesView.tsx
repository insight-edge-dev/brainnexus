"use client";

/**
 * /creative/references (Mission 45, PROPOSED beyond RC4): examples a brand likes or refuses. What can be measured in the
 * file is measured, the rest is stated by a person, and only an approved reference guides new pieces. The page shows
 * which characteristics are used at the moment and why a reference is not used.
 */
import { useCallback, useId, useState, type FormEvent } from "react";
import { assetPreviewUrl } from "../../lib/creative-client";
import { formatUtc } from "../../lib/format";
import { MAX_UPLOAD_BYTES, mediaToolsApi } from "../../lib/media-tools";
import type { ApiMode } from "../../lib/mode";
import { FORMATS, KINDS, PARTS, RIGHTS, missing, originWord, referencesApi, words, type ReferenceIn, type ReferenceOut, type ReferencesOut } from "../../lib/references-client";
import { useSandbox } from "../../lib/use-sandbox";
import { pickBrand } from "../../lib/use-workflow";
import { LabHeader, OfflineLab, useBrands } from "../creative-lab/shared";
import { BrandSelect, errText, newKey } from "../forms/shared";
import { SectionGate } from "../m41/common";
import { FilterRow, FilterSelect, StateTag } from "../ui/kit";
import { EmptyState, Notice } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";

const NONE = Promise.resolve(null);

export function ReferencesView({ mode }: { mode: ApiMode }) {
  const id = useId();
  const brands = useBrands(mode);
  const [chosen, setChosen] = useState("");
  const brand = pickBrand(brands.state.data?.items, chosen);
  const load = useCallback(() => (brand ? referencesApi.list(brand) : NONE), [brand]);
  const list = useSandbox<ReferencesOut | null>(mode, load);
  const header = <LabHeader title="References" current="/creative/references" subtitle="Examples that show how this brand should look. Approved ones guide every new piece." onRefresh={mode === "connected-sandbox" ? list.refresh : undefined} />;
  if (mode !== "connected-sandbox")
    return (
      <>
        {header}
        <OfflineLab what="The reference library" />
      </>
    );
  return (
    <ResourceGate resources={[brands]} header={header} loadingLabel="Loading the references…" rows={2}>
      {() => (
        <>
          {header}
          <div className="stack">
            <BrandSelect id={`${id}-brand`} brands={brands.state.data?.items ?? []} value={brand} onChange={setChosen} />
            {brand ? (
              <SectionGate state={list.state} retry={list.retry} what="The references" testId="references-state" rows={3}>
                {(d) => (d ? <Library key={brand} brand={brand} d={d} changed={list.refresh} /> : null)}
              </SectionGate>
            ) : (
              <EmptyState title="No brand in scope">Your account has no brand here. Choose the brand of a client in its workspace.</EmptyState>
            )}
          </div>
        </>
      )}
    </ResourceGate>
  );
}

function Library({ brand, d, changed }: { brand: string; d: ReferencesOut; changed: () => void }) {
  const [kind, setKind] = useState("");
  const [verdict, setVerdict] = useState("");
  const rows = d.items.filter((r) => (!kind || r.kind === kind) && (!verdict || r.verdict === verdict));
  return (
    <>
      <InUse d={d} />
      {d.may_add ? <Add brand={brand} added={changed} /> : <Notice>Adding a reference needs the editor or publisher role of this client&apos;s team.</Notice>}
      <section className="card card-pad stack" aria-labelledby="ref-list-h" data-testid="references-list">
        <h2 id="ref-list-h">Library</h2>
        <FilterRow count={`${rows.length} of ${d.items.length}`} onReset={kind || verdict ? () => (setKind(""), setVerdict("")) : undefined}>
          <FilterSelect label="Kind" value={kind} onChange={setKind} options={[{ value: "", label: "All kinds" }, ...Object.entries(KINDS).map(([value, label]) => ({ value, label }))]} />
          <FilterSelect label="Decision" value={verdict} onChange={setVerdict} options={[{ value: "", label: "Any" }, { value: "pending", label: "Waiting" }, { value: "approved", label: "Approved" }, { value: "rejected", label: "Refused" }]} />
        </FilterRow>
        {rows.length === 0 ? (
          <p className="muted">{d.items.length ? "Nothing matches these filters." : "No reference yet. Add a piece the brand likes, or its logo, to give new pieces a direction."}</p>
        ) : (
          <ul className="list" style={{ display: "grid", gap: "1rem", gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 20rem), 1fr))" }}>
            {rows.map((r) => (
              <Item key={r.reference_id} r={r} d={d} brand={brand} changed={changed} />
            ))}
          </ul>
        )}
      </section>
      <p className="small muted">{d.note}</p>
    </>
  );
}

function InUse({ d }: { d: ReferencesOut }) {
  return (
    <section className="card card-pad stack" aria-labelledby="ref-use-h" data-testid="references-in-use">
      <h2 id="ref-use-h">What new pieces follow now</h2>
      <dl className="kv">
        {d.guides.map((g) => (
          <div key={g.format_kind} style={{ display: "contents" }}>
            <dt>{FORMATS[g.format_kind] ?? words(g.format_kind)}</dt>
            <dd data-testid={`guide-${g.format_kind}`}>
              {g.guide ? (
                <>
                  {(g.guide.notes ?? []).map((n) => (
                    <span key={n} className="pill info" style={{ marginRight: "0.4rem", marginBottom: "0.3rem" }}>
                      {n}
                    </span>
                  ))}
                  {g.guide.primary ? <Swatch colours={[g.guide.primary, g.guide.accent].filter((c): c is string => !!c)} /> : null}
                </>
              ) : (
                <span className="muted">No approved reference: the design follows the brand and its subject.</span>
              )}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function Swatch({ colours }: { colours: string[] }) {
  return (
    <span className="row" style={{ gap: "0.3rem", display: "inline-flex" }} role="img" aria-label={`Colours ${colours.join(", ")}`}>
      {colours.map((c) => (
        <span key={c} title={c} style={{ width: 22, height: 22, borderRadius: 5, background: c, border: "1px solid var(--border)" }} />
      ))}
    </span>
  );
}

function Add({ brand, added }: { brand: string; added: () => void }) {
  const id = useId();
  const empty = { kind: "carousel" as ReferenceIn["kind"], title: "", rights: "own" as ReferenceIn["rights"], note: "", expires: "", primary: "", accent: "" };
  const [f, setF] = useState(empty);
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [round, setRound] = useState(0); // empties the file field after a stored reference
  const set = (k: keyof typeof empty) => (e: { target: { value: string } }) => setF((x) => ({ ...x, [k]: e.target.value }));
  const why = missing({ ...f, file: !!file });
  async function send(e: FormEvent) {
    e.preventDefault();
    if (why || busy) return;
    setError(null);
    setDone(null);
    try {
      let sha: string | null = null;
      if (file) {
        if (file.size > MAX_UPLOAD_BYTES) throw new Error("The file is larger than 64 MB.");
        setBusy("Storing the file…");
        const stored = await mediaToolsApi.upload(brand, f.title.trim(), file, newKey());
        sha = String(stored.sha256);
      }
      setBusy("Measuring…");
      const colour = (c: string) => (/^#[0-9a-f]{6}$/i.test(c) ? c : null);
      const r = await referencesApi.add(
        { brand_id: brand, kind: f.kind, title: f.title.trim(), rights: f.rights, rights_note: f.note.trim(), expires_on: f.expires || null, asset_sha256: sha, primary_colour: colour(f.primary), accent_colour: colour(f.accent) },
        newKey(),
      );
      setDone(`"${r.title}" is stored and measured. It is used after somebody with the approver role has approved it.`);
      setF(empty);
      setFile(null);
      setRound((n) => n + 1);
      added();
    } catch (x) {
      setError(errText(x));
    } finally {
      setBusy("");
    }
  }
  return (
    <form className="card card-pad stack" onSubmit={send} aria-labelledby={`${id}-h`} data-testid="reference-add">
      <h2 id={`${id}-h`}>Add a reference</h2>
      <div style={{ display: "grid", gap: "0.8rem", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 14rem), 1fr))" }}>
        <div className="field">
          <label htmlFor={`${id}-kind`}>What it is</label>
          <select id={`${id}-kind`} className="select" value={f.kind} onChange={(e) => setF((x) => ({ ...x, kind: e.target.value as ReferenceIn["kind"] }))}>
            {Object.entries(KINDS).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-title`}>Name</label>
          <input id={`${id}-title`} className="input" value={f.title} maxLength={160} onChange={set("title")} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-file`}>File (PNG, JPEG, WebP or MP4)</label>
          <input key={round} id={`${id}-file`} className="input" type="file" accept="image/png,image/jpeg,image/webp,video/mp4" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-rights`}>Right to use it</label>
          <select id={`${id}-rights`} className="select" value={f.rights} onChange={(e) => setF((x) => ({ ...x, rights: e.target.value as ReferenceIn["rights"] }))}>
            {Object.entries(RIGHTS).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-note`}>Licence or permission</label>
          <input id={`${id}-note`} className="input" value={f.note} maxLength={500} onChange={set("note")} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-until`}>May be used until</label>
          <input id={`${id}-until`} className="input" type="date" value={f.expires} onChange={set("expires")} />
        </div>
        {f.kind === "palette" || f.kind === "logo" || f.kind === "guideline" ? (
          <>
            <div className="field">
              <label htmlFor={`${id}-c1`}>Main colour (else measured)</label>
              <input id={`${id}-c1`} className="input" placeholder="#17385B" value={f.primary} maxLength={7} onChange={set("primary")} />
            </div>
            <div className="field">
              <label htmlFor={`${id}-c2`}>Accent colour (else measured)</label>
              <input id={`${id}-c2`} className="input" placeholder="#D09A3A" value={f.accent} maxLength={7} onChange={set("accent")} />
            </div>
          </>
        ) : null}
      </div>
      <div className="row" style={{ flexWrap: "wrap" }}>
        <button type="submit" className="btn btn-primary" disabled={!!why || !!busy} data-testid="reference-add-send">
          {busy || "Store and measure"}
        </button>
        {why ? <span className="small muted">{why}</span> : null}
      </div>
      {error ? <Notice tone="bad">Not stored: {error}</Notice> : null}
      {done ? <Notice tone="ok">{done}</Notice> : null}
    </form>
  );
}

const TAG = { pending: "waiting", approved: "approved", rejected: "blocked" } as const;

function Item({ r, d, brand, changed }: { r: ReferenceOut; d: ReferencesOut; brand: string; changed: () => void }) {
  const src = r.asset_sha256 ? assetPreviewUrl(brand, r.asset_sha256) : null;
  const film = r.mime_type?.startsWith("video/");
  const found = Array.isArray(r.measured?.colours) ? (r.measured.colours as { colour: string }[]).map((c) => c.colour) : [];
  const own = [r.primary_colour, r.accent_colour].filter((c): c is string => !!c);
  return (
    <li className="card stack" style={{ padding: "0.9rem", alignContent: "start" }} data-testid="reference" data-verdict={r.verdict}>
      <div style={{ height: 190, display: "grid", placeItems: "center", background: "var(--surface-2, transparent)", borderRadius: 8, overflow: "hidden" }}>
        {src && film ? (
          <video controls preload="metadata" src={src} aria-label={r.title} style={{ maxWidth: "100%", maxHeight: 190 }} />
        ) : src ? (
          // eslint-disable-next-line @next/next/no-img-element -- authorized same-origin preview bytes, not a static asset
          <img src={src} alt={r.title} loading="lazy" style={{ maxWidth: "100%", maxHeight: 190, objectFit: "contain" }} />
        ) : (
          <Swatch colours={own} />
        )}
      </div>
      <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap" }}>
        <strong style={{ overflowWrap: "anywhere" }}>{r.title}</strong>
        <StateTag state={TAG[r.verdict as keyof typeof TAG] ?? "unknown"}>{r.verdict === "rejected" ? "Refused" : undefined}</StateTag>
      </div>
      <p className="small muted" style={{ margin: 0 }}>
        {KINDS[r.kind as ReferenceIn["kind"]] ?? r.kind} · {RIGHTS[r.rights as ReferenceIn["rights"]] ?? r.rights}
        {r.expires_on ? ` · until ${r.expires_on}` : ""} · added {formatUtc(r.created_at)}
      </p>
      <p className="small" style={{ margin: 0 }} data-testid="reference-use">
        {r.guides ? (r.verdict === "rejected" ? "New pieces stay away from it." : "New pieces follow it.") : `Not used: ${r.guides_not_because}.`} {r.used_in_briefs ? `Took part in ${r.used_in_briefs} brief(s).` : ""}
      </p>
      {r.verdict_reason ? <p className="small muted" style={{ margin: 0 }}>Reason: {r.verdict_reason}</p> : null}
      <Swatch colours={own.length ? own : found} />
      <Describe r={r} d={d} brand={brand} changed={changed} />
      <Decide r={r} d={d} brand={brand} changed={changed} />
    </li>
  );
}

function useAction(changed: () => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function run(what: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await what();
      changed();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, run };
}

function Describe({ r, d, brand, changed }: { r: ReferenceOut; d: ReferencesOut; brand: string; changed: () => void }) {
  const id = useId();
  const stated = Object.fromEntries(r.characteristics.filter((c) => c.origin === "recorded").map((c) => [c.part, c.value]));
  const [say, setSay] = useState<Record<string, string>>(stated);
  const { busy, error, run } = useAction(changed);
  const same = JSON.stringify(Object.entries(say).filter(([, v]) => v).sort()) === JSON.stringify(Object.entries(stated).sort());
  return (
    <details data-testid="reference-describe">
      <summary>Characteristics ({r.characteristics.filter((c) => c.origin !== "unknown").length} known)</summary>
      <div className="stack" style={{ paddingTop: "0.6rem" }}>
        {r.characteristics.map((c) => (
          <div key={c.part} className="field">
            <label htmlFor={`${id}-${c.part}`}>
              {PARTS[c.part] ?? words(c.part)} <span className="muted small">({originWord(c.origin)})</span>
            </label>
            <select id={`${id}-${c.part}`} className="select" disabled={!d.may_add || busy} value={say[c.part] ?? ""} onChange={(e) => setSay((x) => ({ ...x, [c.part]: e.target.value }))}>
              <option value="">{c.origin === "measured" ? `${words(c.value)} (measured)` : "Not stated"}</option>
              {(d.vocabulary[c.part] ?? []).map((v) => (
                <option key={v} value={v}>
                  {words(v)}
                </option>
              ))}
            </select>
          </div>
        ))}
        {d.may_add ? (
          <>
            {r.verdict !== "pending" ? <p className="small muted">A changed description needs a new decision.</p> : null}
            <button type="button" className="btn btn-sm" disabled={busy || same} onClick={() => run(() => referencesApi.describe(r.reference_id, { brand_id: brand, recorded: Object.fromEntries(Object.entries(say).filter(([, v]) => v)) }, newKey()))}>
              {busy ? "Saving…" : "Save the description"}
            </button>
          </>
        ) : null}
        {error ? <Notice tone="bad">Not saved: {error}</Notice> : null}
      </div>
    </details>
  );
}

function Decide({ r, d, brand, changed }: { r: ReferenceOut; d: ReferencesOut; brand: string; changed: () => void }) {
  const id = useId();
  const [reason, setReason] = useState("");
  const { busy, error, run } = useAction(changed);
  const ready = reason.trim().length >= 3 && !busy;
  const decide = (verdict: "approved" | "rejected") => run(() => referencesApi.decide(r.reference_id, { brand_id: brand, verdict, reason: reason.trim() }, newKey()));
  return (
    <div className="stack">
      {d.may_decide ? (
        <>
          <div className="field">
            <label htmlFor={`${id}-why`}>{r.verdict === "pending" ? "What is good or bad about it" : "Decide again, because"}</label>
            <input id={`${id}-why`} className="input" value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} />
          </div>
          <div className="row" style={{ flexWrap: "wrap" }}>
            <button type="button" className="btn btn-primary btn-sm" disabled={!ready || r.verdict === "approved"} onClick={() => decide("approved")}>
              Approve
            </button>
            <button type="button" className="btn btn-sm" disabled={!ready || r.verdict === "rejected"} onClick={() => decide("rejected")}>
              Refuse
            </button>
          </div>
        </>
      ) : r.verdict === "pending" ? (
        <p className="small muted" style={{ margin: 0 }}>The decision needs the approver or administrator role.</p>
      ) : null}
      {d.may_add || d.may_decide ? (
        <button type="button" className="btn btn-sm" style={{ justifySelf: "start" }} disabled={busy} onClick={() => run(() => referencesApi.archive(r.reference_id, brand, newKey()))}>
          Archive
        </button>
      ) : null}
      {error ? <Notice tone="bad">Not done: {error}</Notice> : null}
    </div>
  );
}
