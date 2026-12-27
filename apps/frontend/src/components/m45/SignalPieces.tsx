"use client";

/**
 * What can be made of the approved observations of a brand (Mission 45, C012 and C097): news becomes a short update for the
 * channel, a question people ask becomes a piece that answers it. This sends a content request; an editor accepts it there.
 */
import Link from "next/link";
import { useId, useState } from "react";
import type { ContentRequestFromSignal, SignalPiece } from "../../contracts/generated";
import { contentHref } from "../../lib/content-client";
import { REQUEST_ERROR_TEXT, REQUEST_FORMATS, contentRequestsApi } from "../../lib/content-requests-client";
import { formatUtc } from "../../lib/format";
import { registerErrorText } from "../../lib/multiclient-client";
import { ActionStatus, useAction } from "../m37/common";
import { ToneBadge } from "../m41ld/common";

registerErrorText(REQUEST_ERROR_TEXT);
type Format = NonNullable<ContentRequestFromSignal["format"]>;

function One({ brand, x, mayAsk, onSent }: { brand: string; x: SignalPiece; mayAsk: boolean; onSent: () => void }) {
  const id = useId();
  const a = useAction();
  const [format, setFormat] = useState<Format>("whatsapp");
  const update = x.make === "update";
  const waiting = x.request_state === "SUBMITTED";
  const again = x.request_state === "DECLINED" || x.request_state === "CANCELLED";
  const send = async () => {
    const ok = await a.run(async () => {
      await contentRequestsApi.fromSignal({ brand_id: brand, run_id: x.run_id, signal_id: x.signal_id, format });
      return "The request was sent. An editor of your team answers it.";
    });
    if (ok) onSent();
  };
  return (
    <li className="card card-pad stack" style={{ gap: "0.5rem" }} data-testid="signal-piece" data-make={x.make}>
      <div className="row" style={{ justifyContent: "space-between", gap: "0.75rem", flexWrap: "wrap" }}>
        <strong>{x.topic}</strong>
        <ToneBadge tone={update ? "warn" : "idle"}>{update ? "News" : "People ask this"}</ToneBadge>
      </div>
      {x.claim ? <p style={{ margin: 0 }}>{x.claim}</p> : null}
      <p className="small muted" style={{ margin: 0 }}>
        Seen at {x.seen_by.join(" and ")} on {formatUtc(x.observed_at)}. Holds until {formatUtc(x.expires_at)}.
      </p>
      {x.why_not ? (
        <p className="small" style={{ margin: 0 }} data-testid="signal-piece-why-not">{x.why_not}</p>
      ) : waiting || x.request_state === "ACCEPTED" ? (
        <p className="small" style={{ margin: 0 }} data-testid="signal-piece-sent">
          {waiting ? "It was asked for and waits for an answer. " : "It was accepted. "}
          {x.content_id ? <Link href={contentHref(x.content_id, null)}>Open the piece</Link> : <Link href="/content/requests">Open the requests</Link>}
        </p>
      ) : mayAsk ? (
        <div className="row" style={{ gap: "0.75rem", flexWrap: "wrap", alignItems: "end" }}>
          {update ? null : (
            <div className="field" style={{ margin: 0 }}>
              <label htmlFor={id}>Answer it as</label>
              <select id={id} className="select" value={format} onChange={(e) => setFormat(e.target.value as Format)} data-testid="signal-piece-format">
                {REQUEST_FORMATS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </div>
          )}
          <button type="button" className="btn btn-sm btn-primary" disabled={a.busy} onClick={() => void send()} data-testid="signal-piece-ask">
            {a.busy ? "Sending…" : `${update ? "Ask for a channel update" : "Ask for an answer"}${again ? " again" : ""}`}
          </button>
          {again ? <span className="small muted">The last request was {x.request_state === "DECLINED" ? "declined" : "withdrawn"}.</span> : null}
        </div>
      ) : null}
      <ActionStatus a={a} testId="signal-piece" />
    </li>
  );
}

export function SignalPieces({ brand, pieces, mayAsk, onSent }: { brand: string; pieces: SignalPiece[]; mayAsk: boolean; onSent: () => void }) {
  return (
    <section className="stack" aria-label="Make something of it" data-testid="signal-pieces">
      <h3 style={{ margin: 0 }}>Make something of it</h3>
      <p className="small muted" style={{ margin: 0 }}>
        News becomes a short text update for the channel. It reports only what was approved here, and once it runs out it can neither be made nor go out. A question becomes a piece that answers it from approved knowledge. Each piece still needs its own approval.
      </p>
      <ul className="stack" style={{ listStyle: "none", margin: 0, padding: 0 }}>
        {pieces.map((x) => <One key={`${x.run_id}|${x.signal_id}`} brand={brand} x={x} mayAsk={mayAsk} onSent={onSent} />)}
      </ul>
    </section>
  );
}
