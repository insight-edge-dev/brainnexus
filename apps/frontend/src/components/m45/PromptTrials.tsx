"use client";

/** Mission 45, /prompts: try a version with a stated share of the pieces of this brand, and test a version again with the model of now. */
import Link from "next/link";
import { useCallback, useEffect, useId, useState } from "react";
import type { PromptReleaseOut, PromptTrial, PromptTrialGroup, PromptTrialList } from "../../contracts/generated";
import { ldKey } from "../../lib/category-intel";
import { formatUtc } from "../../lib/format";
import { PIECE_DECISION, TRIAL_STATE, intelApi } from "../../lib/intelligence-use";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { usePropertyLimit, WHOLE_BRAND } from "../forms/shared";
import { ReasonDialog, RoleNote, useAction } from "../m37/common";
import { LdStatus, SyntheticMark, ToneBadge } from "../m41ld/common";
import { EmptyState, Notice } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";

type Ask = "stop" | "resume" | "propose" | "accept" | "decline";
const ASK: Record<Ask, { button: string; title: string; explain: string; done: string; tone: "primary" | "success" | "danger" }> = {
  stop: { button: "Stop the trial", title: "Stop this trial", explain: "From the next step of any piece on, all pieces work with the version before. What was made stays, and its figures stay visible.", done: "Stopped. All pieces work with the version before.", tone: "danger" },
  resume: { button: "Let it go on", title: "Let this trial go on", explain: "The new version was approved as written less often than the version before. If you let the trial go on, its share of the new pieces works with it again. It is held again when enough new pieces were decided and it is still worse. Say why you want to go on.", done: "The trial goes on with the same share of the new pieces.", tone: "danger" },
  propose: { button: "Propose it for all pieces", title: "Propose the version for all pieces", explain: "Nothing changes by the proposal. Another person decides.", done: "Proposed. Another person decides; until then nothing changes.", tone: "primary" },
  accept: { button: "Use it for all pieces", title: "Use this version for all pieces", explain: "From the next piece on every piece of this brand works with it. It can be taken back at any time.", done: "Accepted. Every new piece of this brand works with it.", tone: "success" },
  decline: { button: "Decline", title: "Decline the proposal", explain: "The version before stays in use. The trial and its figures stay visible.", done: "Declined. The version before stays in use.", tone: "danger" },
};

export function PromptTrials({ mode, brand, tenant, tick, onChanged }: { mode: ApiMode; brand: string; tenant: string | null; tick: number; onChanged: () => void }) {
  const id = useId();
  const of = { brand_id: brand, tenant_id: tenant };
  const load = useCallback(() => intelApi.trials(brand, tenant), [brand, tenant]);
  const list = useSandbox<PromptTrialList>(mode, load);
  const { refresh } = list;
  const a = useAction();
  const [ask, setAsk] = useState<{ t: PromptTrial; what: Ask } | null>(null);
  const limit = usePropertyLimit(mode, WHOLE_BRAND);
  useEffect(() => {
    if (tick) refresh();
  }, [tick, refresh]);
  return (
    <section className="card" aria-labelledby={`${id}-h`} data-testid="prompt-trials">
      <div className="card-head">
        <div>
          <h2 id={`${id}-h`}>Trials</h2>
          <p>A share of the pieces of this brand works with the new version, all others with the version before. The system decides which piece is in which group, and it never changes. A version that turns out clearly worse is held by itself, and a person decides how it goes on. The result is a proposal; a second person decides.</p>
        </div>
      </div>
      <div className="card-body stack">
        <LdStatus a={a} testId="trial" />
        <RoleNote reason={limit} testId="trial-limit" />
        <ResourceGate resources={[list]} header={null} loadingLabel="Loading the trials…" rows={1}>
          {() => {
            const items = list.state.data?.items ?? [];
            if (items.length === 0)
              return (
                <EmptyState icon="refresh" title="No trial yet." testId="trials-empty">
                  Open the versions of an instruction below and choose “Try with a share”.
                </EmptyState>
              );
            return items.map((t) => <Trial key={t.trial_id} t={t} busy={a.busy || !!limit} onAsk={(what) => setAsk({ t, what })} />);
          }}
        </ResourceGate>
      </div>
      {ask ? (
        <ReasonDialog
          title={ASK[ask.what].title}
          confirmLabel={ASK[ask.what].button}
          tone={ASK[ask.what].tone}
          busy={a.busy}
          reasonLabel="Your note (kept with the trial)"
          testId="trial-dialog"
          onCancel={() => setAsk(null)}
          onConfirm={(note) => {
            const { t, what } = ask;
            setAsk(null);
            a.run(async () => {
              const key = ldKey(`trial-${what}`);
              if (what === "stop" || what === "resume" || what === "propose") await intelApi.trialStep(t.trial_id, what, { ...of, note }, key);
              else await intelApi.trialDecision(t.trial_id, { ...of, note, accept: what === "accept" }, key);
              refresh();
              onChanged();
              return ASK[what].done;
            });
          }}
        >
          <p>{ASK[ask.what].explain}</p>
        </ReasonDialog>
      ) : null}
    </section>
  );
}

function Trial({ t, busy, onAsk }: { t: PromptTrial; busy: boolean; onAsk: (w: Ask) => void }) {
  const s = TRIAL_STATE[t.state];
  const r = t.result;
  const group = (g: PromptTrialGroup, name: string, share: number) => (
    <tr>
      <th scope="row">
        {name}, {share} % <div className="cell-sub">{g.version_id ? <code>{g.version_id.split("@").pop()}</code> : "no piece yet"}</div>
      </th>
      <td>{g.pieces}</td>
      <td>{g.decided}</td>
      <td>{g.as_written}</td>
      <td className="small">
        {[g.practice ? `${g.practice} practice` : "", g.mixed ? `${g.mixed} changed version on the way` : ""].filter(Boolean).join(", ") || "none"}
      </td>
    </tr>
  );
  return (
    <article className="card card-pad stack" data-testid="trial-card" data-state={t.state}>
      <div className="row" style={{ justifyContent: "space-between", gap: "0.75rem", flexWrap: "wrap" }}>
        <strong>
          {t.used_for.join(", ")}: version <code>{t.version_id.split("@").pop()}</code> with {t.share} % of the pieces
        </strong>
        <ToneBadge tone={s.tone} testId="trial-state">
          {s.text}
        </ToneBadge>
      </div>
      <p className="small muted" style={{ margin: 0 }}>
        Started by {t.started_by}, {formatUtc(t.started_at)}. Reason: {t.reason}
      </p>
      <div className="table-wrap">
        <table>
          <caption className="sr-only">The two groups of this trial</caption>
          <thead>
            <tr>
              <th scope="col">Group</th>
              <th scope="col">Pieces</th>
              <th scope="col">Real pieces decided</th>
              <th scope="col">Approved as written</th>
              <th scope="col">Not counted</th>
            </tr>
          </thead>
          <tbody>
            {group(t.new, "New version", t.share)}
            {group(t.before, "Version before", 100 - t.share)}
          </tbody>
        </table>
      </div>
      <p className="small" style={{ margin: 0 }} data-testid="trial-result">
        {r.text}
        {r.low != null && r.high != null ? ` The share of pieces approved as written differs by ${Math.round(r.low * 100)} to ${Math.round(r.high * 100)} points, with 95 % certainty.` : ""}
      </p>
      {t.state === "held" ? (
        <Notice tone="bad" icon="alert">
          <span data-testid="trial-held">
            <strong>Held by the system.</strong> New pieces work with the version before. Stop the trial, or let it go on with a reason.
          </span>
        </Notice>
      ) : null}
      {t.pieces.length ? (
        <details className="small">
          <summary>The pieces, newest first</summary>
          <ul style={{ margin: 0, paddingLeft: "1.1rem" }}>
            {t.pieces.map((p) => (
              <li key={p.execution_id} data-testid="trial-piece" data-arm={p.arm}>
                <Link href={`/content/pr-${p.execution_id}`}>{p.topic ?? "Piece without a recorded subject"}</Link>: {p.arm === "new" ? "new version" : "version before"}, {PIECE_DECISION[p.decision]}
                {p.model_id ? `, model ${p.model_id}` : ""} {p.practice ? <SyntheticMark synthetic /> : null}
              </li>
            ))}
          </ul>
        </details>
      ) : null}
      {t.events.length ? (
        <ul className="small muted" style={{ margin: 0, paddingLeft: "1.1rem" }} aria-label="What happened to this trial">
          {t.events.map((e) => (
            <li key={`${e.kind}-${e.at}`}>
              {TRIAL_STATE[e.kind].text}
              {e.kind === "held" ? "" : ` by ${e.by}`}, {formatUtc(e.at)}: {e.note}
            </li>
          ))}
        </ul>
      ) : null}
      <div className="btn-row">
        {t.state === "held" ? (
          <button type="button" className="btn btn-sm" disabled={busy || !t.can_resume} onClick={() => onAsk("resume")} data-testid="trial-resume">
            {ASK.resume.button}
          </button>
        ) : null}
        {t.state === "running" || t.state === "held" ? (
          <button type="button" className="btn btn-sm btn-danger" disabled={busy} onClick={() => onAsk("stop")} data-testid="trial-stop">
            {ASK.stop.button}
          </button>
        ) : null}
        {t.state === "stopped" ? (
          <button type="button" className="btn btn-sm btn-primary" disabled={busy || !t.can_propose} title={t.can_propose ? undefined : r.text} onClick={() => onAsk("propose")} data-testid="trial-propose">
            {ASK.propose.button}
          </button>
        ) : null}
        {t.state === "proposed" ? (
          <>
            <button type="button" className="btn btn-sm btn-success" disabled={busy || !t.can_decide} title={t.can_decide ? undefined : "Another person decides about your proposal"} onClick={() => onAsk("accept")} data-testid="trial-accept">
              {ASK.accept.button}
            </button>
            <button type="button" className="btn btn-sm" disabled={busy || !t.can_decide} title={t.can_decide ? undefined : "Another person decides about your proposal"} onClick={() => onAsk("decline")} data-testid="trial-decline">
              {ASK.decline.button}
            </button>
          </>
        ) : null}
      </div>
    </article>
  );
}

/** What can be done with one version, in the list of versions: try it with a share, or test it again with the model of now. */
export function VersionActions({ release, brand, tenant, disabled, limited, onChanged }: { release: PromptReleaseOut; brand: string; tenant: string | null; disabled: boolean; limited: boolean; onChanged: () => void }) {
  const id = useId();
  const of = { brand_id: brand, tenant_id: tenant };
  const a = useAction();
  const [ask, setAsk] = useState<"trial" | "test" | null>(null);
  const [share, setShare] = useState("20");
  const waits = (release.models ?? []).filter((m) => m.test_needed);
  const n = Number(share);
  const bad = !Number.isInteger(n) || n < 5 || n > 50;
  const live = release.state === "APPROVED" || release.state === "PENDING_APPROVAL";
  if (!live) return null;
  return (
    <div className="stack" style={{ gap: "0.4rem" }}>
      {waits.map((m) => (
        <span key={m.task} className="small" data-testid="version-model">
          Not used for “{m.task}”: tested {m.tested_with?.length ? `with ${m.tested_with.join(", ")}` : "with no model name"}, the model is now {m.model_now}.
        </span>
      ))}
      <div className="btn-row">
        {waits.length ? (
          <button type="button" className="btn btn-sm" disabled={disabled || a.busy} onClick={() => setAsk("test")} data-testid="version-test">
            Test with the model of now
          </button>
        ) : null}
        {release.trial ? (
          <span className="small muted">Trial: {TRIAL_STATE[release.trial].text.toLowerCase()}</span>
        ) : (
          <button type="button" className="btn btn-sm" disabled={disabled || limited || a.busy} onClick={() => setAsk("trial")} data-testid="version-try">
            Try with a share
          </button>
        )}
      </div>
      <LdStatus a={a} testId="version" />
      {ask === "trial" ? (
        <ReasonDialog
          title="Try this version with a share of the pieces"
          confirmLabel="Start the trial"
          busy={a.busy}
          reasonLabel="Why you try it (kept with the trial)"
          confirmDisabled={bad}
          testId="version-dialog"
          onCancel={() => setAsk(null)}
          onConfirm={(reason) => {
            setAsk(null);
            a.run(async () => {
              await intelApi.startTrial({ ...of, execution_id: release.execution_id, share: n, reason }, ldKey("trial"));
              onChanged();
              return release.state === "APPROVED" ? `Started with ${n} % of the new pieces.` : `Stored. It starts with ${n} % of the pieces once another person approves the version.`;
            });
          }}
        >
          <p>{release.state === "APPROVED" ? "This version is in use for all pieces now. During the trial only the share works with it, the others with the version before." : "The version still waits for approval. The trial starts when another person approves it; without a trial it would be used for all pieces."}</p>
          <div className="field">
            <label htmlFor={`${id}-s`}>Share of the new pieces, in percent (5 to 50)</label>
            <input id={`${id}-s`} className="input" inputMode="numeric" value={share} onChange={(e) => setShare(e.target.value)} data-testid="version-share" />
          </div>
        </ReasonDialog>
      ) : null}
      {ask === "test" ? (
        <ReasonDialog
          title="Test this version with the model of now"
          confirmLabel="Test"
          busy={a.busy}
          reasonLabel="Subject to test with"
          testId="version-dialog"
          onCancel={() => setAsk(null)}
          onConfirm={(topic) => {
            setAsk(null);
            a.run(async () => {
              const r = await intelApi.testVersion(release.execution_id, { ...of, topic }, ldKey("version-test"));
              onChanged();
              return r.test.passed ? "Tested: every check passed. The version is used with this model from the next piece on." : "Tested: a check failed. The version is not used with this model.";
            });
          }}
        >
          <p>The checks look at the exact request this version makes. No model is asked and nothing is spent, so they say nothing about the quality of an answer.</p>
        </ReasonDialog>
      ) : null}
    </div>
  );
}
