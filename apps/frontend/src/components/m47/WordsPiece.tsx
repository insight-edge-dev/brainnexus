"use client";

/**
 * Mission 47 (C065, PROPOSED): a piece that is only words, an article. Nobody presents or speaks and no picture is ordered, so there is
 * nothing to choose but the topic. The practice run and the real one are the ones of every other piece.
 */
import Link from "next/link";
import { useId, useState } from "react";
import { contentHref } from "../../lib/content-client";
import type { Piece } from "../../lib/create-content";
import { executionHref } from "../../lib/executions-client";
import { intentKey } from "../../lib/multiclient-client";
import { productionApi } from "../../lib/production-client";
import { spendingApi } from "../../lib/spending-client";
import type { Desk } from "../avatar-studio/parts";
import { ActionStatus, RoleNote, useAction } from "../m37/common";
import { PieceCredits } from "../m45/commercial/PieceCredits";
import { RealRun } from "../m45/RealRun";

const REVIEW = "Read and approve it";

export function WordsPiece({ desk, piece, language, topic, onTopic }: { desk: Desk; piece: Piece; language: "en" | "hi"; topic: string; onTopic: (v: string) => void }) {
  const id = useId();
  const { tenant, brand } = desk.at;
  const [purpose, setPurpose] = useState("");
  const [started, setStarted] = useState<string | null>(null);
  const [turn, setTurn] = useState(0);
  const a = useAction();
  if (!desk.author || !brand) return <RoleNote reason="An editor or publisher of the client starts an article." />;
  const t = topic.trim();
  const why = purpose.trim();
  const now = { brand_id: brand, pipeline: piece.pipeline, topic: t, language, text_only: true, ...(why ? { other_purpose: why } : {}) };
  const bad = t.length < 3 || (why.length > 0 && why.length < 3);
  const practise = () =>
    a.run(async () => {
      const run = await productionApi.start({ ...now, ai_mode: "mock" }, intentKey("words-run"));
      setStarted(run.run_id);
      setTurn((n) => n + 1);
      return "The simulated run has started.";
    });
  return (
    <section className="card" aria-label="Start an article" data-testid="words-piece">
      <div className="card-head">
        <h2>Start an article</h2>
      </div>
      <div className="card-body stack">
        <p className="small muted" style={{ margin: 0 }} data-testid="words-note">
          An article is words only: a title, several sections with a heading, and the title and description for search engines. It uses only approved knowledge of the brand. A person reads and approves it. It is not posted: publishing on a website is switched off.
        </p>
        <div className="form-grid">
          <div className="field">
            <label htmlFor={`${id}-t`}>Topic</label>
            <input id={`${id}-t`} className="input" maxLength={200} value={topic} onChange={(e) => onTopic(e.target.value)} data-testid="words-topic" />
          </div>
          <div className="field">
            <label htmlFor={`${id}-w`}>What is this one for? (only if the brand already has an article on the subject)</label>
            <input id={`${id}-w`} className="input" maxLength={300} value={purpose} onChange={(e) => setPurpose(e.target.value)} data-testid="words-purpose" />
          </div>
        </div>
        <span className="btn-row">
          <button type="button" className="btn btn-primary" disabled={a.busy || bad} onClick={() => void practise()} data-testid="words-start">
            Start a simulated run
          </button>
        </span>
        <PieceCredits key={turn} pipeline={piece.pipeline} />
        <p className="small muted">A simulated run makes a labelled sample. It asks no provider and costs no money.</p>
        {started ? (
          <span className="btn-row">
            <Link className="btn btn-primary" href={executionHref("production", started, tenant)} data-testid="words-open-run">
              Follow the run
            </Link>
            <Link className="btn" href={contentHref(`pr-${started}`, tenant)} data-testid="words-open-item">
              {REVIEW}
            </Link>
          </span>
        ) : null}
        <ActionStatus a={a} testId="words" />
        <RealRun api={spendingApi} piece={() => Promise.resolve({ piece: now, people: null })} signature={JSON.stringify(now)} disabled={a.busy || bad} tenant={tenant} onStarted={() => setTurn((n) => n + 1)} review={REVIEW} />
      </div>
    </section>
  );
}
