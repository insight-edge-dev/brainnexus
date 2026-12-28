"use client";

/**
 * Mission 44 (operator OP-11, beyond RC4; sandbox, pre-T00): the people of the presenter videos and the voices, with their
 * previews and the state of the recorded consent. The Super Admin picks who presents and what the client may choose; the
 * client sees the same cards, cut down to what is open to it. Choosing never replaces the consent.
 */
import { useId, useState, type ReactNode } from "react";
import type { PersonConsent, PresenterChoice, VoiceChoice } from "../../contracts/generated";
import { consentText, engineText, languageName, webUrl } from "../../lib/provider-selection-client";
import { Icon } from "../ui/Icon";

export function Consent({ c }: { c: PersonConsent }) {
  const ok = c.status === "IN_FORCE";
  return (
    <span className={`badge ${ok ? "badge-ok" : "badge-warn"}`} data-testid="person-consent" data-status={c.status} title={consentText(c)}>
      {ok ? "Allowed use recorded" : "Not cleared for use yet"}
    </span>
  );
}

function Face({ f }: { f: PresenterChoice }) {
  const [play, setPlay] = useState(false);
  const [broken, setBroken] = useState(false);
  const picture = webUrl(f.preview_image_url);
  const video = webUrl(f.preview_video_url);
  return (
    <div className="person-face">
      {play && video ? (
        <video src={video} controls autoPlay playsInline poster={picture ?? undefined} aria-label={`Sample of ${f.name || f.avatar_id}`} data-testid="person-video" />
      ) : picture && !broken ? (
        // eslint-disable-next-line @next/next/no-img-element -- the provider's public sample picture, not a file of the product
        <img src={picture} alt={`Look of ${f.name || f.avatar_id}`} loading="lazy" referrerPolicy="no-referrer" onError={() => setBroken(true)} />
      ) : (
        <Icon name="user" size={28} />
      )}
      {video && !play ? (
        <button type="button" className="btn btn-sm person-play" onClick={() => setPlay(true)} data-testid="person-play">
          <Icon name="play" size={12} /> Sample
        </button>
      ) : null}
    </div>
  );
}

/** One avatar. `children`: what this page lets the person do with it. */
export function PresenterCard({ f, picked = false, children }: { f: PresenterChoice; picked?: boolean; children?: ReactNode }) {
  return (
    <li className={`person-card${picked ? " is-picked" : ""}`} data-testid="person-card" data-id={f.avatar_id} data-picked={picked}>
      <Face f={f} />
      <div className="stack" style={{ gap: "0.3rem", padding: "0.6rem" }}>
        <strong>{f.name || "Name not reported"}</strong>
        <span className="small muted">
          {f.engines.length ? f.engines.map(engineText).join(", ") : "engine not reported"}
          {f.orientation ? ` · ${f.orientation}` : ""}
        </span>
        <span>
          <Consent c={f.consent} /> {f.in_use ? <span className="badge badge-info">In use</span> : null}
        </span>
        {f.tags.length ? <span className="small muted">{f.tags.slice(0, 6).join(", ")}</span> : null}
        <code className="small muted" title={f.avatar_id} style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
          {f.avatar_id}
        </code>
        {children}
      </div>
    </li>
  );
}

export function VoiceRow({ v, picked = false, children }: { v: VoiceChoice; picked?: boolean; children?: ReactNode }) {
  const id = useId();
  const sample = webUrl(v.preview_url);
  return (
    <li className={`voice-row${picked ? " is-picked" : ""}`} aria-labelledby={id} data-testid="voice-row" data-id={v.voice_id} data-picked={picked}>
      <div className="stack grow" style={{ gap: "0.25rem" }}>
        <strong id={id}>{v.name || v.voice_id}</strong>
        <span className="small muted">
          {v.languages.length ? v.languages.map(languageName).join(", ") : "language not reported"}
          {v.in_use_for.length ? ` · in use for ${v.in_use_for.map(languageName).join(", ")}` : ""}
        </span>
        <span>
          <Consent c={v.consent} />
        </span>
        {v.note ? <span className="small">{v.note}</span> : null}
      </div>
      {sample ? (
        <audio src={sample} controls preload="none" aria-label={`Sample of ${v.name || v.voice_id}`} data-testid="voice-sample" />
      ) : (
        <span className="small muted">No sample</span>
      )}
      {children ? <div className="stack" style={{ gap: "0.3rem" }}>{children}</div> : null}
    </li>
  );
}
