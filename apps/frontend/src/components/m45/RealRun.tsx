"use client";

/**
 * Mission 45 (PROPOSED ADR-0076): the same piece, made for real. The page first asks what it may cost at most and what is
 * missing; only then a person can confirm exactly that amount. Looking costs nothing.
 */
import Link from "next/link";
import { useRef, useState } from "react";
import type { PaidOffer } from "../../contracts/generated";
import { contentHref } from "../../lib/content-client";
import { executionHref } from "../../lib/executions-client";
import { intentKey, registerErrorText } from "../../lib/multiclient-client";
import { SandboxApiError } from "../../lib/sandbox-client";
import { SPENDING_ERROR_TEXT, usdOf } from "../../lib/spending-client";
import { providerName } from "../../lib/studio-client";
import { ActionStatus, useAction } from "../m37/common";
import { WideDialog } from "../avatar-studio/parts";
import { CodeField, MissingList } from "./parts";
import "../avatar-studio/studio.css";

registerErrorText(SPENDING_ERROR_TEXT);

type Confirmed = { confirm: boolean; max_microcredits: number; code?: string | null };
/** Who is asked: `spendingApi` for a piece of its own; the next version of a piece has its own two requests. */
export type Paid<P> = { offer: (piece: P) => Promise<PaidOffer>; start: (body: P & Confirmed, key: string) => Promise<{ run_id: string }> };

/**
 * `piece`: gives the piece as it stands now; it is called once for the offer, and exactly that piece is started.
 * `signature`: changes with anything the offer depends on, so an old offer is never confirmed for another piece.
 */
export function RealRun<P extends { topic?: string | null }>({ api, contentId, piece, signature, disabled, tenant, onStarted, review = "Review, approve and schedule it", heading = "Make it for real", intro = "Real AI providers make it and charge money for it. First look at what it may cost at most. Looking costs nothing." }: { api: Paid<P>; contentId?: string | null; heading?: string; intro?: string; review?: string; piece: () => Promise<{ piece: P; people: string | null }>; signature: string; disabled: boolean; tenant: string | null; onStarted?: () => void }) {
  const [seen, setSeen] = useState<{ offer: PaidOffer; piece: P; people: string | null; signature: string } | null>(null);
  const [asking, setAsking] = useState(false);
  const [code, setCode] = useState("");
  const [started, setStarted] = useState<string | null>(null);
  const key = useRef<string | null>(null);
  const a = useAction();
  const now = seen?.signature === signature ? seen : null;
  const look = () =>
    a.run(async () => {
      const p = await piece();
      const offer = await api.offer(p.piece);
      key.current = null;
      setStarted(null);
      setSeen({ offer, ...p, signature });
    });
  const start = async () => {
    const most = now?.offer.max_microcredits ?? null;
    if (!now || most === null) return;
    const ok = await a.run(async () => {
      key.current ??= intentKey("paid-piece"); // the same key after a lost answer: never a second piece
      let run;
      try {
        run = await api.start({ ...now.piece, confirm: true, max_microcredits: most, ...(now.offer.code_needed ? { code: code.trim() } : {}) }, key.current);
      } catch (e) {
        if (e instanceof SandboxApiError && (e.errorCode === "CLIENT_FIGURE_CHANGED" || e.errorCode === "CLIENT_RUN_NOT_POSSIBLE")) setSeen(null); // the offer is out of date
        throw e;
      }
      setStarted(run.run_id);
      setSeen(null);
      setCode("");
      onStarted?.();
      return "The real piece has started. It costs at most the amount you confirmed.";
    });
    if (ok) {
      key.current = null;
      setAsking(false);
    }
  };
  return (
    <div className="stack" data-testid="real-run">
      <h3 className="as-h3">{heading}</h3>
      <p className="small muted" style={{ margin: 0 }}>{intro}</p>
      <span className="btn-row">
        <button type="button" className="btn" disabled={a.busy || disabled} onClick={() => void look()} data-testid="real-look">
          {a.busy && !asking ? "Looking…" : now ? "Look again" : "What does the real piece cost?"}
        </button>
      </span>
      {now ? (
        <div className="stack" data-testid="real-offer" data-possible={String(now.offer.possible)}>
          <p style={{ margin: 0 }}>
            {now.offer.max_usd === null ? "Somebody who may start real pieces sees what this piece costs." : <>This piece costs at most <strong data-testid="real-most">USD {now.offer.max_usd}</strong></>}
            {now.offer.by_provider.length ? <span className="small muted"> ({now.offer.by_provider.map((x) => `${providerName(x.provider_id)} ${usdOf(x.max_microcredits)}`).join(", ")})</span> : null}
          </p>
          {now.people ? <p className="small" style={{ margin: 0 }} data-testid="real-people">{now.people}</p> : null}
          {now.offer.possible && now.offer.max_usd !== null ? (
            <span className="btn-row">
              <button type="button" className="btn btn-primary" disabled={a.busy || disabled} onClick={() => (a.reset(), setAsking(true))} data-testid="real-start">
                Make the real piece
              </button>
            </span>
          ) : (
            <div data-testid="real-missing">
              <strong>It cannot be made for real yet. This is missing:</strong>
              <MissingList items={now.offer.missing} testId="real-missing-list" />
              <p className="small muted">
                A simulated run stays possible. Budgets are on the page <Link href="/spending">Spending approvals</Link>.
              </p>
            </div>
          )}
        </div>
      ) : null}
      {started ? (
        <span className="btn-row">
          <Link className="btn btn-primary" href={executionHref("production", started, tenant)} data-testid="real-open-run">
            Follow the run
          </Link>
          <Link className="btn" href={contentHref(contentId ?? `pr-${started}`, tenant)}>
            {review}
          </Link>
        </span>
      ) : null}
      {asking && now ? null : <ActionStatus a={a} testId="real" />}
      {asking && now ? (
        <WideDialog title="Spend money on this piece?" onClose={() => (a.busy ? undefined : setAsking(false))} testId="real-confirm"
          foot={
            <>
              <button type="button" className="btn" disabled={a.busy} onClick={() => setAsking(false)} data-testid="real-cancel">
                Cancel
              </button>
              <button type="button" className="btn btn-primary" disabled={a.busy || (now.offer.code_needed && code.trim().length < 12)} onClick={() => void start()} data-testid="real-confirm-yes">
                {a.busy ? "Starting…" : `Yes, spend at most USD ${now.offer.max_usd}`}
              </button>
            </>
          }>
          <p>
            Topic: <strong>{now.piece.topic}</strong>
            {now.people ? <><br />{now.people}</> : null}
          </p>
          <p>
            Real providers are asked for this piece. It costs at most <strong>USD {now.offer.max_usd}</strong>. The amount is set aside now; what is not used is free again when the piece is finished. Nothing is published.
          </p>
          {now.offer.code_needed && now.offer.command ? <CodeField command={now.offer.command} value={code} onChange={setCode} testId="real-code" /> : null}
          <ActionStatus a={a} testId="real-start" />
        </WideDialog>
      ) : null}
    </div>
  );
}
