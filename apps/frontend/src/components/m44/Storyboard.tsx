"use client";

/**
 * Mission 44: the storyboard kept with a finished piece: what it was meant to do, and scene by scene what is said, what is
 * shown, how long the presenter is seen and whether the picture fits the topic. Choosing a scene moves the player there.
 */
import { useCallback, type ReactNode } from "react";
import type { ContentStoryboard, PieceStoryboard, StoryboardScene } from "../../contracts/generated";
import { contentApi } from "../../lib/content-client";
import { humanize } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { clock, presenterText, sceneAt, shotText, summary, timeText, transitionText, treatmentText } from "../../lib/storyboard";
import { useSandbox } from "../../lib/use-sandbox";
import { SectionGate } from "../m41/common";
import { Icon } from "../ui/Icon";
import "./storyboard.css";

export function StoryboardPanel({ mode, contentId, tenant, version, stamp, video, second, onSeek }: { mode: ApiMode; contentId: string; tenant: string | null; version: number; stamp: string; video: boolean; second: number | null; onSeek: (seconds: number) => void }) {
  const load = useCallback(() => {
    void stamp; // the piece changed: a page opened while it was being made finds the storyboard when there is one
    return contentApi.storyboard(contentId, tenant, version);
  }, [contentId, tenant, version, stamp]);
  const got = useSandbox<ContentStoryboard>(mode, load);
  return (
    <SectionGate state={got.state} retry={got.retry} what="Storyboard" testId="storyboard-state" rows={2}>
      {(d) =>
        d.storyboard ? (
          <Board b={d.storyboard} onSeek={video ? onSeek : null} now={second === null ? null : sceneAt(d.storyboard.scenes, second)} />
        ) : video ? (
          <p className="small muted" style={{ margin: 0 }} data-testid="storyboard-none">
            This piece was made before storyboards were kept.
          </p>
        ) : null
      }
    </SectionGate>
  );
}

function Fact({ label, wide = false, children }: { label: string; wide?: boolean; children: ReactNode }) {
  return children ? (
    <div className={wide ? "sb-wide" : undefined}>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  ) : null;
}

export function Board({ b, onSeek, now }: { b: PieceStoryboard; onSeek: ((seconds: number) => void) | null; now: number | null }) {
  const w = b.direction;
  const s = summary(b);
  return (
    <section className="card" aria-label="Storyboard" data-testid="storyboard">
      <div className="card-head">
        <div>
          <h2>Storyboard</h2>
          <p>
            {b.scenes.length} scene{b.scenes.length === 1 ? "" : "s"}
            {s.presenter ? ` · ${s.presenter}` : ""}
            {onSeek ? " · Choose a time to see that scene in the video." : ""}
          </p>
        </div>
        {s.fit ? (
          <span className={`badge sb-sum ${s.unfit ? "badge-bad" : "badge-ok"}`} data-testid="storyboard-fit">
            {s.fit}
          </span>
        ) : null}
      </div>
      <div className="card-body">
        <dl className="sb-direction" data-testid="storyboard-direction">
          <Fact label="What it should achieve">{w.objective && /^[a-z_]+$/.test(w.objective) ? humanize(w.objective) : w.objective}</Fact>
          <Fact label="Opening line">{w.hook}</Fact>
          <Fact label="Visual idea">{w.visual_concept}</Fact>
          <Fact label="Where it takes place">{w.setting}</Fact>
          <Fact label="Presenter">{w.presenter}</Fact>
          <Fact label="For whom">{w.audience}</Fact>
          <Fact label="What the viewer should do next">{w.cta}</Fact>
          <Fact label="Must be readable" wide>{w.disclosures.length ? w.disclosures.join(" ") : null}</Fact>
          <Fact label="Must not appear" wide>
            {w.prohibited.length ? (
              <ul className="sb-never" data-testid="storyboard-never">
                {w.prohibited.map((x) => (
                  <li key={x}>{x}</li>
                ))}
              </ul>
            ) : null}
          </Fact>
        </dl>
      </div>
      <ol className="sb-scenes">
        {b.scenes.map((x, i) => (
          <Scene key={`${i}-${x.scene_id}`} s={x} n={i + 1} current={now === i} onSeek={onSeek} />
        ))}
      </ol>
    </section>
  );
}

function Scene({ s, n, current, onSeek }: { s: StoryboardScene; n: number; current: boolean; onSeek: ((seconds: number) => void) | null }) {
  const start = s.start_s;
  const shown = [treatmentText(s.carried_by), s.subject].filter(Boolean).join(": ");
  const time = (
    <>
      <strong>Scene {n}</strong>
      <span className="sb-at">
        {onSeek && start !== null ? <Icon name="play" size={11} /> : null} {start === null && !onSeek ? "" : timeText(s)}
      </span>
    </>
  );
  return (
    <li className="sb-scene" data-testid="storyboard-scene" data-scene={s.scene_id} data-fits={s.relevance ? String(s.relevance.ok) : undefined} aria-current={current ? "true" : undefined}>
      {onSeek && start !== null ? (
        <button type="button" className="sb-time" onClick={() => onSeek(start)} aria-label={`Show scene ${n} in the video, from ${clock(start)}`} data-testid="storyboard-seek">
          {time}
        </button>
      ) : (
        <div className="sb-time">{time}</div>
      )}
      <div className="stack" style={{ gap: "0.65rem", minWidth: 0 }}>
        <p className="sb-said">{s.narration ? <>“{s.narration}”</> : <span className="muted">Nothing is said.</span>}</p>
        <dl className="sb-facts">
          <div className="sb-wide">
            <dt>What is shown</dt>
            <dd>
              {shown || "Not recorded"}
              {s.words ? <div className="muted">Words on screen: “{s.words}”</div> : null}
              {s.background ? <div className="muted">Behind it: {s.background}</div> : null}
              {s.foreground ? <div className="muted">In front: {s.foreground}</div> : null}
              {s.shots.length ? (
                <ul className="sb-shots" aria-label={`Shots of scene ${n}`}>
                  {s.shots.map((x, i) => (
                    <li key={i}>
                      <span className="sb-at">{x.start_s === null ? `Shot ${i + 1}` : `${x.start_s.toFixed(1)}${x.end_s === null ? "" : `–${x.end_s.toFixed(1)}`} s`}</span>
                      <span>{[shotText(x.kind), x.words ? `on screen “${x.words}”` : null, x.motion].filter(Boolean).join(", ") || "Not described"}</span>
                    </li>
                  ))}
                </ul>
              ) : null}
            </dd>
          </div>
          <div>
            <dt>Presenter</dt>
            <dd data-testid="storyboard-presenter">{presenterText(s.presenter)}</dd>
          </div>
          {s.transition ? (
            <div>
              <dt>How the scene begins</dt>
              <dd>{transitionText(s.transition)}</dd>
            </div>
          ) : null}
        </dl>
        <p className="sb-fit" data-testid="storyboard-relevance">
          {s.relevance ? (
            <>
              <span className={`badge ${s.relevance.ok ? "badge-ok" : "badge-bad"}`}>{s.relevance.ok ? "Fits the topic" : "Picture does not fit the topic"}</span>
              <span className={s.relevance.ok ? "muted" : undefined}>{[...s.relevance.reasons, s.relevance.note].filter(Boolean).join(" · ") || (s.relevance.ok ? "" : "No reason was recorded.")}</span>
            </>
          ) : (
            <span className="muted">Not checked against the topic.</span>
          )}
        </p>
      </div>
    </li>
  );
}
