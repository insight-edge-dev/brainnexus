"use client";

/**
 * Stored AI media of a brand and its human rights decisions (Mission 42, operator OP-11/OP-12, beyond RC4).
 *
 * A picture, voice or presenter clip from a provider starts with rights UNDECIDED: designs made from it are held. An
 * approver who did not create the asset records what the licence allows (evidence reference, platforms, optional
 * expiry) or restricts / withdraws it. The backend decides who may do this; a decision approves no content and
 * publishes nothing, and a withdrawal blocks finished designs at once.
 */
import { useCallback, useId, useState } from "react";
import { assetPreviewUrl } from "../../lib/creative-client";
import { creativeLabApi, msText, rightsView, type CreativeLabProviderAsset, type CreativeLabProviderMediaList, type RightsDecision } from "../../lib/creative-lab-client";
import { formatUtc, platformLabel, shortId } from "../../lib/format";
import { roleBlock, ROLE_REQUIREMENTS } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { errText, newKey, useActorRoles } from "../forms/shared";
import { Notice } from "../ui/primitives";
import { Card } from "./shared";

export function MediaRightsPanel({ brand, onChanged }: { brand: string; onChanged?: () => void }) {
  const load = useCallback(() => creativeLabApi.providerMedia(brand), [brand]);
  const { state, refresh } = useSandbox<CreativeLabProviderMediaList>("connected-sandbox", load);
  const block = roleBlock(useActorRoles("connected-sandbox"), ROLE_REQUIREMENTS.mediaRights);
  const [open, setOpen] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const items = state.data?.items ?? [];
  return (
    <Card title="Stored AI media and rights" sub="Pictures, voices and presenter clips made by a provider for this brand. A design made from them is held until an independent approver clears every one." testId="creative-media-rights">
      {done ? <Notice tone="ok">{done}</Notice> : null}
      {state.status === "error" ? (
        <Notice tone="bad">Stored AI media could not be loaded: {state.error?.message ?? "unknown error"}.</Notice>
      ) : !state.data ? (
        <p className="muted small" role="status">
          Loading stored AI media…
        </p>
      ) : items.length === 0 ? (
        <p className="muted small" data-testid="creative-media-rights-empty">
          No AI-generated media is stored for this brand yet. It appears here after an authorized provider run.
        </p>
      ) : (
        <div className="stack" style={{ gap: "0.75rem" }}>
          {items.map((a) => {
            const v = rightsView(a);
            const src = a.role === "artwork" ? assetPreviewUrl(brand, a.asset_sha256) : null;
            return (
              <div key={a.asset_sha256} className="stack" style={{ gap: "0.4rem", borderBottom: "1px solid var(--border)", paddingBottom: "0.75rem" }} data-testid="creative-media-rights-item" data-rights={a.rights}>
                <div className="row" style={{ gap: "0.75rem", alignItems: "center" }}>
                  {src ? (
                    // eslint-disable-next-line @next/next/no-img-element -- authorized same-origin preview bytes, not a static asset
                    <img src={src} alt={`AI-generated picture ${shortId(a.asset_sha256, 8)}`} style={{ width: 72, height: 72, objectFit: "cover", borderRadius: 6 }} />
                  ) : null}
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <strong>{a.role === "artwork" ? "Picture" : a.role === "narration" ? "Voice" : "Presenter clip"}</strong> <span className={`badge ${v.badge}`}>{v.label}</span>
                    <div className="small muted">
                      {a.provider_id} · {a.width && a.height ? `${a.width}×${a.height}` : msText(a.duration_ms)} · {formatUtc(a.created_at)} · <code title={a.asset_sha256}>{shortId(a.asset_sha256, 8)}</code>
                    </div>
                  </div>
                  <button type="button" className="btn btn-sm" disabled={!!block} title={block ?? undefined} onClick={() => (setDone(null), setOpen(open === a.asset_sha256 ? null : a.asset_sha256))} aria-expanded={open === a.asset_sha256}>
                    {a.rights === "UNDECIDED" ? "Decide rights" : "Change decision"}
                  </button>
                </div>
                {open === a.asset_sha256 ? (
                  <RightsForm
                    brand={brand}
                    asset={a}
                    onDone={(msg) => {
                      setOpen(null);
                      setDone(msg);
                      refresh();
                      onChanged?.();
                    }}
                  />
                ) : null}
              </div>
            );
          })}
          {block ? <span className="small muted">{block}</span> : null}
        </div>
      )}
    </Card>
  );
}

function RightsForm({ brand, asset, onDone }: { brand: string; asset: CreativeLabProviderAsset; onDone: (msg: string) => void }) {
  const id = useId();
  const [decision, setDecision] = useState<RightsDecision>("CLEARED");
  const [uses, setUses] = useState<("youtube" | "whatsapp" | "telegram" | "facebook")[]>([]);
  const [evidence, setEvidence] = useState("");
  const [expires, setExpires] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [key] = useState(newKey);
  const clear = decision === "CLEARED";
  const ready = reason.trim().length >= 3 && (!clear || (uses.length > 0 && evidence.trim().length >= 3));
  async function submit() {
    setBusy(true);
    setError(null);
    try {
      await creativeLabApi.decideRights(
        asset.asset_sha256,
        { brand_id: brand, decision, reason: reason.trim(), ...(clear ? { uses, evidence_ref: evidence.trim(), ...(expires ? { expires_at: `${expires}T23:59:59.000Z` } : {}) } : {}) },
        key,
      );
      onDone(clear ? `Rights cleared for ${uses.join(" and ")}. Content approval and publishing are separate steps.` : "Decision recorded: designs made from this media are blocked.");
    } catch (e) {
      setError(errText(e));
      setBusy(false);
    }
  }
  return (
    <div className="stack" style={{ gap: "0.5rem" }} data-testid="creative-media-rights-form">
      <div className="grid grid-3">
        <div className="field">
          <label htmlFor={`${id}-d`}>Decision</label>
          <select id={`${id}-d`} className="select" value={decision} onChange={(e) => setDecision(e.target.value as RightsDecision)}>
            <option value="CLEARED">Cleared for use</option>
            <option value="RESTRICTED">Restricted (do not use)</option>
            <option value="REVOKED">Withdraw an earlier clearance</option>
          </select>
        </div>
        {clear ? (
          <>
            <div className="field">
              <label htmlFor={`${id}-e`}>Licence record reference</label>
              <input id={`${id}-e`} className="input" maxLength={201} value={evidence} onChange={(e) => setEvidence(e.target.value)} placeholder="e.g. licence:openai-terms-2026" />
            </div>
            <div className="field">
              <label htmlFor={`${id}-x`}>Licence ends (optional)</label>
              <input id={`${id}-x`} className="input" type="date" value={expires} onChange={(e) => setExpires(e.target.value)} />
            </div>
          </>
        ) : null}
      </div>
      {clear ? (
        <div className="row small" role="group" aria-label="Platforms the licence covers">
          Covers:
          {(["youtube", "whatsapp", "telegram", "facebook"] as const).map((u) => (
            <label key={u} className="row" style={{ gap: "0.25rem" }}>
              <input type="checkbox" checked={uses.includes(u)} onChange={() => setUses((x) => (x.includes(u) ? x.filter((y) => y !== u) : [...x, u]))} /> {platformLabel(u)}
            </label>
          ))}
        </div>
      ) : null}
      <div className="field">
        <label htmlFor={`${id}-r`}>Reason</label>
        <input id={`${id}-r`} className="input" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
      </div>
      {error ? <Notice tone="bad">Decision refused: {error}</Notice> : null}
      <div>
        <button type="button" className="btn btn-primary btn-sm" disabled={busy || !ready} onClick={submit}>
          {busy ? "Saving…" : "Record decision"}
        </button>
      </div>
    </div>
  );
}
