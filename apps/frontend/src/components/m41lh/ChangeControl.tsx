"use client";

/**
 * Mission 41 lane H (RC4 QA501-Q07-05 challenge/replay, QA501-Q09-02 self-heal isolation, T18; sandbox, pre-T00):
 * the change-control view of a Learning Center version and the self-heal health check. The backend decides: a stale
 * or poisoned proposal is HELD (final; corrected only by a new proposal that references it), the approval is the
 * independent human recheck bound to the sandbox replay, and a self-heal repair is only a PROPOSAL by
 * ``system:self-heal`` that an independent human must recheck and promote. Nothing here approves or applies anything.
 */
import { useState } from "react";
import type { LearningHealthOut, LearningProposalOut } from "../../contracts/generated";
import { humanize, shortId } from "../../lib/format";
import { ccText, changeControlApi, holdReasons, incidentTone, isolationText, lhKey, lineageRows, originText, recheckText, replayText } from "../../lib/owner-toggles";
import { useAction } from "../m37/common";
import { LdStatus, ToneBadge } from "../m41ld/common";

export function ChangeControlCell({ p }: { p: LearningProposalOut }) {
  const cc = p.change_control;
  const reasons = holdReasons(p);
  const lineage = lineageRows(p);
  return (
    <div data-testid="learning-change-control" data-held={cc?.held ? "true" : "false"} data-origin={p.origin ?? "human"}>
      <div className="cell-sub">{originText(p.origin)}</div>
      {p.base_proposal_id ? <div className="cell-sub">made against version {shortId(p.base_proposal_id)}</div> : <div className="cell-sub">made against the code defaults (no active version)</div>}
      {p.corrects_proposal_id ? <div className="cell-sub">corrects held proposal {shortId(p.corrects_proposal_id)}</div> : null}
      {cc?.held ? (
        <div data-testid="learning-hold">
          <ToneBadge tone="bad">HELD at {humanize(cc.hold_stage ?? "replay").toLowerCase()}</ToneBadge>
          <ul className="small" style={{ margin: "0.25rem 0 0", paddingLeft: "1.1rem" }}>
            {reasons.map((r, i) => (
              <li key={i}>
                <code>{r.code}</code>: {r.detail || ccText(r.code)}
              </li>
            ))}
          </ul>
          <div className="cell-sub">Final: correct it with a new proposal that references it. Trust settings were not changed.</div>
        </div>
      ) : null}
      {cc?.replayed ? (
        <div className="cell-sub" data-testid="learning-replay">
          {replayText(cc)} · sha256 {shortId(cc.replay_sha256 ?? null, 12)}
        </div>
      ) : null}
      <div className="cell-sub" data-testid="learning-recheck">
        {recheckText(p)}
      </div>
      {lineage.length ? (
        <div className="cell-sub" data-testid="learning-lineage">
          lineage:{" "}
          {lineage
            .map((l) => `${humanize(l.kind).toLowerCase()} ${shortId(l.id)}${l.verdict ? ` (${l.verdict})` : ""}`)
            .join(" · ")}
        </div>
      ) : null}
      {cc?.next_step ? <div className="cell-sub">next: {cc.next_step}</div> : null}
    </div>
  );
}

type Kind = "retrieval_weighting" | "prompt_template" | "strategy";

export function HealthCheckCard({
  scope,
  blocked,
  onChanged,
}: {
  scope: { scope_level: "brand" | "shared"; tenant_id: string | null; brand_id: string | null };
  blocked: string | null;
  onChanged: () => void;
}) {
  const [kind, setKind] = useState<Kind>("retrieval_weighting");
  const [target, setTarget] = useState("composer.weights");
  const [result, setResult] = useState<LearningHealthOut | null>(null);
  const a = useAction();
  const run = () =>
    a.run(async () => {
      const r = await changeControlApi.healthCheck({ ...scope, kind, target_key: kind === "retrieval_weighting" ? "composer.weights" : target }, lhKey("health"));
      setResult(r);
      onChanged();
      return null;
    });
  return (
    <section className="card section" aria-labelledby="health-h" data-testid="learning-health">
      <div className="card-head">
        <div>
          <h2 id="health-h">Self-heal health check</h2>
          <p className="small muted">
            Checks the active version (integrity, schema, synthetic benchmark). A fault opens one bounded repair proposal by <code>system:self-heal</code> (an earlier known-good version); it never changes the live version, authority, permissions or caps, and an independent human must recheck and promote it.
          </p>
        </div>
      </div>
      <div className="card-body stack">
        <div className="form-grid">
          <div className="field">
            <label htmlFor="health-kind">Kind</label>
            <select
              id="health-kind"
              className="select"
              value={kind}
              onChange={(e) => {
                const k = e.target.value as Kind;
                setKind(k);
                setTarget(k === "retrieval_weighting" ? "composer.weights" : k === "prompt_template" ? "prompt:w12.brief" : "strategy:topic_mix");
              }}
              data-testid="learning-health-kind"
            >
              <option value="retrieval_weighting">Retrieval weighting (composer)</option>
              <option value="prompt_template">Prompt template</option>
              <option value="strategy">Content strategy</option>
            </select>
          </div>
          {kind !== "retrieval_weighting" ? (
            <div className="field">
              <label htmlFor="health-target">Target key</label>
              <input id="health-target" className="input" value={target} maxLength={100} onChange={(e) => setTarget(e.target.value)} data-testid="learning-health-target" />
            </div>
          ) : null}
        </div>
        <LdStatus a={a} testId="learning-health" />
        <div>
          <button type="button" className="btn btn-sm" disabled={a.busy || !!blocked} onClick={run} data-testid="learning-health-run">
            {a.busy ? "Checking…" : "Run health check"}
          </button>
        </div>
        {result ? (
          <div className="small" data-testid="learning-health-result" data-incident={result.incident}>
            <ToneBadge tone={incidentTone(result.incident)}>{humanize(result.incident)}</ToneBadge> {result.note ?? ""}
            {result.problems.length ? (
              <ul style={{ margin: "0.25rem 0 0", paddingLeft: "1.1rem" }}>
                {result.problems.map((x) => (
                  <li key={x.code}>
                    <code>{x.code}</code>: {ccText(x.code)}
                  </li>
                ))}
              </ul>
            ) : null}
            {result.repair ? (
              <div className="cell-sub">
                repair proposal v{result.repair.version} ({shortId(result.repair.proposal_id)}) by {result.repair.proposed_by} · {humanize(result.repair.status)}
                {result.repair_created ? " · opened now" : ""}
              </div>
            ) : null}
            <div className="cell-sub" data-testid="learning-health-isolation">
              {isolationText(result.isolation)}
            </div>
          </div>
        ) : null}
      </div>
    </section>
  );
}
