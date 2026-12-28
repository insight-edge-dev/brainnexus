"use client";

/**
 * /learning: the Learning Center (Mission 41 Lane D, operator-approved beyond RC4; sandbox, pre-T00). Learning is
 * proposal based and versioned: a proposal (retrieval weighting for the composer or a content
 * strategy) is evaluated offline on a SYNTHETIC benchmark (recorded, never counted as real evidence), approved by a
 * human who is not the proposer, activated (superseding the previous version) and can be rolled back to the previous
 * version. There is no fine-tuning, no automatic application and no cross-client learning: a brand proposal changes
 * only that brand; a shared proposal is platform-only. GET /learning/benchmark · GET/POST /learning/proposals ·
 * POST /learning/proposals/from-memory · POST /learning/proposals/from-execution (Mission 41 Lane G, finding 7: an
 * independently approved W16 / W18 result of this brand seeds a strategy proposal that cites it) ·
 * POST /learning/proposals/{id}/evaluate|approve|activate|rollback|reject.
 * The ACTIVE retrieval weights are consumed by the composer, the ACTIVE strategy by topic choice, script and automation.
 * Prompt templates are not offered: agent prompts stay under prompt-registry governance (D-17); old versions stay readable.
 */
import { useCallback, useId, useState } from "react";
import type { LearningBenchmark, LearningProposalList, LearningProposalOut } from "../../contracts/generated";
import type { MemoryList, MemoryProposalItem } from "../../contracts/pending";
import {
  ACTION_TEXT,
  TARGET_RE,
  WEIGHT_KEYS,
  WEIGHT_TEXT,
  evaluationChecks,
  evaluationPassed,
  fromExecutionForm,
  ldKey,
  learningApi,
  parseTopicMix,
  proposalActions,
  proposalTone,
  seedSourceText,
  weightErrors,
  type LearningAction,
  type ScopeLevel,
  type WeightKey,
} from "../../lib/category-intel";
import { formatUtc, humanize, shortId } from "../../lib/format";
import { memoryApi } from "../../lib/memory-client";
import type { ApiMode } from "../../lib/mode";
import type { Optional } from "../../lib/optional";
import { countText, flagText } from "../../lib/reported";
import { ROLE_REQUIREMENTS, roleBlock } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { FormErrors, WHOLE_BRAND } from "../forms/shared";
import { ConnectedOnly, ReasonDialog, RoleNote, ScopeBar, useAction, useWorkspaceScope } from "../m37/common";
import { EmptyState, KpiCard } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { LabelLine, LdHeader, LdStatus, NoBrandInScope, SyntheticMark, ToneBadge } from "./common";
// Mission 41 lane H (RC4 QA501-Q07-05, QA501-Q09-02, T18): change control (held / recheck / lineage) and self-heal
import { correctable } from "../../lib/owner-toggles";
import { kindText, LearningMonitor } from "../m43/LearningMonitor";
import { Experiments } from "../m45/Experiments";
import { PeopleLearning } from "../m45/PeopleLearning";
import { ChangeControlCell, HealthCheckCard } from "../m41lh/ChangeControl";

const WEIGHT: Record<string, string> = { relevance: "fits the question", freshness: "how new", level_brand: "from the brand", level_client: "from the client", level_shared: "shared" };
const sourceText = (s: string | null | undefined) => (!s ? "not reported" : s === "default" ? "Standard" : /:v(\d+)$/.test(s) ? `Version ${/:v(\d+)$/.exec(s)![1]}` : s);
const PROPOSER = ROLE_REQUIREMENTS.learningProposer;
const APPROVER = { anyOf: ["tenant_admin", "sandbox_approver", "platform_admin"], what: "Approving, activating, rolling back or rejecting a learning proposal" } as const;
const SHARED = { anyOf: ["platform_admin"], what: "Shared (platform-wide) learning" } as const;

function Header() {
  return (
    <LdHeader
      area="client"
      title="Learning Center"
      subtitle="Improvements proposed from experience. Each one is tested, approved by a second person, and can be taken back. Nothing is learned across clients."
    />
  );
}

export function LearningCenterView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="The Learning Center" />
      </>
    );
  return <Connected mode={mode} />;
}

function Connected({ mode }: { mode: ApiMode }) {
  const scope = useWorkspaceScope(mode);
  const [level, setLevel] = useState<ScopeLevel>("brand");
  const tenant = scope.tenantId;
  const brand = scope.brandId;
  const shared = level === "shared";
  const loadBench = useCallback(() => learningApi.benchmark(), []);
  const bench = useSandbox<LearningBenchmark>(mode, loadBench);
  const loadList = useCallback(
    () => (shared ? learningApi.proposals({ scope_level: "shared" }) : tenant && brand ? learningApi.proposals({ scope_level: "brand", tenant_id: tenant, brand_id: brand }) : Promise.resolve(null as LearningProposalList | null)),
    [shared, tenant, brand],
  );
  const list = useSandbox(mode, loadList);
  const refresh = list.refresh;
  const roles = scope.roles;
  const proposeBlock = roleBlock(roles, shared ? SHARED : PROPOSER);
  const limit = !shared && scope.property ? WHOLE_BRAND : null; // a proposal changes nothing yet; what decides, starts or stops something does
  const approveBlock = roleBlock(roles, shared ? SHARED : APPROVER) ?? limit;
  const changeBlock = proposeBlock ?? limit;
  const clientViewer = !!roles && roles.includes("client_viewer");
  return (
    <ResourceGate resources={[scope.ctx]} header={<Header />} loadingLabel="Loading your memberships…" rows={1}>
      {() => (
        <>
          <Header />
          <ScopeBar scope={scope} testId="learning-scope" />
          <div className="row section" style={{ gap: "0.75rem", flexWrap: "wrap" }}>
            <nav className="tabs" aria-label="Learning scope" role="tablist">
              <button type="button" role="tab" className="tab" aria-selected={!shared} onClick={() => setLevel("brand")} data-testid="learning-level-brand">
                This brand
              </button>
              {scope.admin ? (
                <button type="button" role="tab" className="tab" aria-selected={shared} onClick={() => setLevel("shared")} data-testid="learning-level-shared">
                  Shared (platform)
                </button>
              ) : null}
            </nav>
            <span className="small muted">{shared ? "Shared learning applies to brands without their own active version; platform administrators only." : "A brand proposal changes only this brand."}</span>
          </div>
          {clientViewer ? (
            <div className="notice warn section" data-testid="learning-internal">
              <div>The Learning Center is internal: read-only accounts can neither read nor change what is proposed here.</div>
            </div>
          ) : null}
          <BenchmarkCard state={bench.state} />
          {!shared && (!tenant || !brand) ? (
            <NoBrandInScope scope={scope} testId="learning-no-brand" />
          ) : (
            <ResourceGate resources={[list]} header={null} loadingLabel="Loading learning proposals…" rows={2}>
              {() => {
                const l = list.state.data as LearningProposalList;
                return (
                  <>
                    <div className="grid grid-kpi section" data-testid="learning-flags">
                      <KpiCard icon="refresh" label="Proposals" value={countText(l.proposals.length)} note={shared ? "for all brands" : "for this brand"} />
                      <KpiCard icon="cpu" label="Fine-tuning" value={flagText(l.fine_tuning)} note="never automatic" testId="learning-fine-tuning" />
                      <KpiCard icon="shield" label="Cross-client learning" value={flagText(l.cross_client_learning)} testId="learning-cross-client" />
                      <KpiCard icon="analytics" label="How knowledge is weighed" value={sourceText(l.active_weights_source)} note={l.active_weights ? Object.entries(l.active_weights).map(([k, v]) => `${WEIGHT[k] ?? k} ${v}`).join(" · ") : "not reported"} testId="learning-active-weights" />
                    </div>
                    {!shared && tenant && brand && !clientViewer ? <PeopleLearning key={`p|${tenant}|${brand}`} mode={mode} tenant={tenant} brand={brand} blocked={proposeBlock} asideBlocked={changeBlock} onChanged={refresh} /> : null}
                    <ProposalsTable
                      proposals={l.proposals}
                      scope={{ scope_level: level, tenant_id: shared ? null : tenant, brand_id: shared ? null : brand }}
                      blocked={approveBlock}
                      onChanged={refresh}
                    />
                    {!shared && tenant && brand && !clientViewer ? (
                      <Experiments key={`e|${tenant}|${brand}`} mode={mode} tenant={tenant} brand={brand} proposeBlock={changeBlock} approveBlock={approveBlock} onChanged={refresh} />
                    ) : null}
                    <HealthCheckCard scope={{ scope_level: level, tenant_id: shared ? null : tenant, brand_id: shared ? null : brand }} blocked={proposeBlock} onChanged={refresh} />
                    {!shared && tenant && brand && !clientViewer ? <LearningMonitor key={`m|${tenant}|${brand}`} mode={mode} tenant={tenant} brand={brand} proposals={l.proposals} proposeBlock={changeBlock} approveBlock={approveBlock} /> : null}
                    <div className="grid grid-2 section" style={{ alignItems: "start" }}>
                      <CreateProposal
                        key={`${level}|${tenant}|${brand}`}
                        level={level}
                        tenant={shared ? null : tenant}
                        brand={shared ? null : brand}
                        baseline={l.active_weights ?? bench.state.data?.default_weights ?? null}
                        held={l.proposals.filter((x) => x.status === "HELD")}
                        blocked={proposeBlock}
                        onCreated={refresh}
                      />
                      {!shared && tenant && brand ? <FromMemory key={`${tenant}|${brand}`} mode={mode} tenant={tenant} brand={brand} blocked={proposeBlock} onCreated={refresh} /> : null}
                      {!shared && tenant && brand ? <FromExecution key={`x|${tenant}|${brand}`} tenant={tenant} brand={brand} blocked={proposeBlock} onCreated={refresh} /> : null}
                    </div>
                  </>
                );
              }}
            </ResourceGate>
          )}
          <LabelLine />
        </>
      )}
    </ResourceGate>
  );
}

function BenchmarkCard({ state }: { state: { status: string; data: LearningBenchmark | null; error: { message: string; error_code: string } | null } }) {
  const b = state.data;
  return (
    <section className="card card-pad section" data-testid="learning-benchmark">
      {state.status === "error" && state.error ? (
        <p className="small muted" style={{ margin: 0 }}>
          Benchmark: {state.error.message} (<code>{state.error.error_code}</code>)
        </p>
      ) : !b ? (
        <p className="small muted" style={{ margin: 0 }}>
          Loading the test benchmark…
        </p>
      ) : (
        <p className="small" style={{ margin: 0 }}>
          <SyntheticMark synthetic={b.synthetic} /> Every proposal is measured with the same {b.cases.length} test cases. Counts as evidence:{" "}
          <strong data-testid="learning-benchmark-evidence">{b.counts_as_evidence ? "YES" : "NO"}</strong>. The result only decides whether a proposal may be approved.
        </p>
      )}
    </section>
  );
}

type Scope = { scope_level: ScopeLevel; tenant_id: string | null; brand_id: string | null };

function ProposalsTable({ proposals, scope, blocked, onChanged }: { proposals: LearningProposalOut[]; scope: Scope; blocked: string | null; onChanged: () => void }) {
  const a = useAction();
  const [dialog, setDialog] = useState<{ p: LearningProposalOut; action: LearningAction } | null>(null);
  const run = (p: LearningProposalOut, action: LearningAction, reason?: string) =>
    a.run(async () => {
      const r = await learningApi.transition(p.proposal_id, action, { ...scope, reason: reason ?? null }, ldKey(`learning-${action}`));
      onChanged();
      if (action === "evaluate") return `Evaluated v${r.version}: ${evaluationPassed(r.evaluation) ? "every check passed" : "a check failed (it cannot be approved)"} · test data, not evidence.`;
      if (action === "rollback") return `Rolled back v${r.version}. ${r.restored ? `Version ${shortId(r.restored)} is active again.` : r.previous_proposal_id ? "The version before is not used again, because knowledge it was built on was withdrawn or is no longer trusted. The standard settings apply." : "There is no previous version: the standard settings apply."}`;
      return `${kindText(r.kind)}, version ${r.version}, is now ${humanize(r.status).toLowerCase()}.`;
    });
  return (
    <section className="card section" aria-labelledby="proposals-h">
      <div className="card-head">
        <div>
          <h2 id="proposals-h">Proposals and versions</h2>
          <p className="small muted">First it is tested, then another person approves it, then it is put in use. Rolling back restores the previous version.</p>
        </div>
      </div>
      <div className="card-body stack">
        <RoleNote reason={blocked} testId="learning-approver-note" />
        <LdStatus a={a} testId="learning" />
        {proposals.length === 0 ? (
          <EmptyState icon="refresh" title="No learning proposal in this scope." testId="learning-empty" />
        ) : (
          <div className="table-wrap">
            <table data-testid="learning-table">
              <thead>
                <tr>
                  <th scope="col">Proposal</th>
                  <th scope="col">Status</th>
                  <th scope="col">Test evaluation</th>
                  <th scope="col">Change control</th>
                  <th scope="col">Decisions</th>
                  <th scope="col">Actions</th>
                </tr>
              </thead>
              <tbody>
                {proposals.map((p) => {
                  const passed = evaluationPassed(p.evaluation);
                  return (
                    <tr key={p.proposal_id} data-testid="learning-row" data-status={p.status} data-kind={p.kind}>
                      <td className="cell-title">
                        {kindText(p.kind)}, version {p.version}
                        {p.kind === "retrieval_weighting" || p.target_key === "strategy:topic_mix" ? null : <div className="cell-sub">For: {targetText(p.target_key)}</div>}
                        <div className="cell-sub">{p.rationale}</div>
                        <div className="cell-sub">
                          by {p.proposed_by} · {formatUtc(p.proposed_at)}
                          {p.source_memory_proposal_id ? <> · seeded from memory proposal {shortId(p.source_memory_proposal_id)}</> : null}
                        </div>
                        <PayloadLine p={p} />
                        {seedSourceText(p.payload) ? (
                          <div className="cell-sub" data-testid="learning-seed-source">
                            {seedSourceText(p.payload)}
                          </div>
                        ) : null}
                      </td>
                      <td>
                        <ToneBadge tone={proposalTone(p.status)}>{humanize(p.status)}</ToneBadge>
                        {p.auto_apply === false ? <div className="cell-sub">never put in use by itself</div> : <div className="cell-sub">put in use by itself: {flagText(p.auto_apply)}</div>}
                      </td>
                      <td className="small">
                        {passed === null ? (
                          <span className="muted">not evaluated</span>
                        ) : (
                          <>
                            <ToneBadge tone={passed ? "ok" : "bad"}>{passed ? "passed" : "failed"}</ToneBadge> <SyntheticMark synthetic={p.evaluation_synthetic} />
                            <div className="cell-sub">
                              {evaluationChecks(p.evaluation)
                                .map((c) => `${CHECKED[c.check] ?? humanize(c.check)} ${c.passed === null ? "not reported" : c.passed ? "✓" : "✗"}`)
                                .join(" · ")}
                            </div>
                            <div className="cell-sub">
                              {p.counts_as_evidence ? "counts as evidence" : "a test with practice data, no evidence"} · {formatUtc(p.evaluated_at)}
                            </div>
                          </>
                        )}
                      </td>
                      <td className="small">
                        <ChangeControlCell p={p} />
                      </td>
                      <td className="small">
                        {p.approved_by ? <div>approved by {p.approved_by} · {formatUtc(p.approved_at)}</div> : null}
                        {p.activated_by ? <div>activated by {p.activated_by} · {formatUtc(p.activated_at)}</div> : null}
                        {p.superseded_at ? <div>superseded {formatUtc(p.superseded_at)}</div> : null}
                        {p.rolled_back_by ? <div>rolled back by {p.rolled_back_by} · {p.rollback_reason ?? "no reason reported"}</div> : null}
                        {p.rejected_by ? <div>rejected by {p.rejected_by} · {p.reject_reason ?? "no reason reported"}</div> : null}
                        {!p.approved_by && !p.rejected_by ? <span className="muted">no decision yet</span> : null}
                      </td>
                      <td>
                        <div className="btn-row">
                          {proposalActions(p).map((act) => {
                            const t = ACTION_TEXT[act];
                            const disabled = a.busy || (act === "approve" ? !p.may_decide : act !== "evaluate" && !!blocked);
                            return (
                              <button
                                key={act}
                                type="button"
                                className={`btn btn-sm ${t.tone === "success" ? "btn-success" : t.tone === "danger" ? "btn-danger" : ""}`}
                                disabled={disabled}
                                onClick={() => (t.needsReason ? setDialog({ p, action: act }) : run(p, act))}
                                data-testid={`learning-${act}`}
                              >
                                {t.label}
                              </button>
                            );
                          })}
                          {proposalActions(p).length === 0 ? <span className="small muted">final</span> : null}
                          {p.why_not && OWN[p.why_not] ? <span className="small muted" data-testid="learning-own">{OWN[p.why_not]}</span> : null}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
      {dialog ? (
        <ReasonDialog
          title={`${ACTION_TEXT[dialog.action].label} ${humanize(dialog.p.kind).toLowerCase()} v${dialog.p.version}?`}
          confirmLabel={ACTION_TEXT[dialog.action].label}
          tone="danger"
          busy={a.busy}
          testId="learning-dialog"
          onCancel={() => setDialog(null)}
          onConfirm={(reason) => {
            const d = dialog;
            setDialog(null);
            run(d.p, d.action, reason);
          }}
        >
          {dialog.action === "rollback" ? <p>The previous version becomes active again; without one, the standard settings apply. The rolled-back version stays in the history.</p> : <p>A rejected proposal is final.</p>}
        </ReasonDialog>
      ) : null}
    </section>
  );
}

/** Why this person may not approve it, as the server says (``why_not``). */
const OWN: Record<string, string | undefined> = {
  OWN_WORK: "You proposed this: another person approves it.",
  STARTED_REPAIR: "You started the check that proposed this: another person approves it.",
  NOT_READY: "The test has to run again before somebody can approve it.",
};
const CHECKED: Record<string, string> = {
  weights_complete_and_bounded: "Every weight is there and within its limits", no_metric_regression: "Finds nothing worse than before", has_topic_placeholder: "Has a place for the subject",
  only_known_placeholders: "Uses only known places", not_instruction_like: "Holds no hidden order to the AI", renders_on_synthetic_samples: "Works with the test cases", shares_between_0_and_1: "Every share is between 0 and 1",
  shares_sum_to_1: "The shares add up to 1", format_shares_sum_to_1: "The shares of the formats add up to 1", topic_keys: "The subjects are written correctly",
};
const targetText = (key: string): string => (key.startsWith("feedback:") ? `what people said about ${humanize(key.slice(9)).toLowerCase()}` : humanize(key.replace(/[:.]/g, " ")).toLowerCase());

function PayloadLine({ p }: { p: LearningProposalOut }) {
  const pl = p.payload ?? {};
  if (p.kind === "retrieval_weighting" && pl.weights && typeof pl.weights === "object") {
    return (
      <div className="cell-sub" data-testid="learning-payload">
        weights {Object.entries(pl.weights as Record<string, unknown>).map(([k, v]) => `${k} ${String(v)}`).join(" · ")}
      </div>
    );
  }
  if (p.kind === "prompt_template" && typeof pl.template === "string") return <div className="cell-sub">template: {pl.template.slice(0, 140)}</div>;
  if (p.kind === "strategy" && pl.topic_mix && typeof pl.topic_mix === "object") {
    const prefs = (pl.topic_preferences ?? {}) as { reinforce?: string[]; avoid?: string[] };
    const more = [
      prefs.reinforce?.length ? `more of: ${prefs.reinforce.join(", ")}` : "",
      prefs.avoid?.length ? `not again: ${prefs.avoid.join(", ")}` : "",
      typeof pl.hook_style === "string" ? `opening: ${humanize(pl.hook_style)}` : "",
      pl.format_mix && typeof pl.format_mix === "object" ? `formats: ${Object.entries(pl.format_mix as Record<string, unknown>).map(([k, v]) => `${humanize(k)} ${String(v)}`).join(", ")}` : "",
      Array.isArray(pl.brief_guidance) ? `writing: ${(pl.brief_guidance as string[]).join(" / ")}` : "",
      typeof pl.language === "string" ? `only ${pl.language === "hi" ? "Hindi" : "English"} pieces` : "",
    ].filter(Boolean);
    return (
      <div className="cell-sub">
        {Object.keys(pl.topic_mix as Record<string, unknown>).join() === "other" ? "subjects stay as they are" : `subjects: ${Object.entries(pl.topic_mix as Record<string, unknown>).map(([k, v]) => `${humanize(k)} ${String(v)}`).join(" · ")}`}
        {typeof pl.cadence_per_week === "number" ? ` · ${pl.cadence_per_week}/week` : ""}
        {more.map((x) => (
          <div key={x}>{x}</div>
        ))}
      </div>
    );
  }
  return <div className="cell-sub">checksum {shortId(p.payload_sha256, 12)}</div>;
}

type Kind = "retrieval_weighting" | "strategy";

function CreateProposal({ level, tenant, brand, baseline, held, blocked, onCreated }: { level: ScopeLevel; tenant: string | null; brand: string | null; baseline: Record<string, number> | null; held: LearningProposalOut[]; blocked: string | null; onCreated: () => void }) {
  const id = useId();
  const [kind, setKind] = useState<Kind>("retrieval_weighting");
  const [weights, setWeights] = useState<Record<WeightKey, string>>(() => Object.fromEntries(WEIGHT_KEYS.map((k) => [k, baseline && typeof baseline[k] === "number" ? String(baseline[k]) : ""])) as Record<WeightKey, string>);
  const [target, setTarget] = useState("strategy:topic_mix");
  const [mix, setMix] = useState("");
  const [cadence, setCadence] = useState("");
  const [more, setMore] = useState("");
  const [avoid, setAvoid] = useState("");
  const [hook, setHook] = useState("");
  const [guidance, setGuidance] = useState("");
  const [language, setLanguage] = useState("");
  const [rationale, setRationale] = useState("");
  const [corrects, setCorrects] = useState("");
  const a = useAction();
  const w = Object.fromEntries(WEIGHT_KEYS.map((k) => [k, weights[k].trim() === "" ? null : Number(weights[k])])) as Record<WeightKey, number | null>;
  const tm = parseTopicMix(mix);
  const lines = (s: string) => s.split("\n").map((x) => x.trim()).filter(Boolean);
  const [moreTopics, avoidTopics, tips] = [lines(more), lines(avoid), lines(guidance)];
  const errors: string[] = [];
  const warnings: string[] = [];
  if (kind === "retrieval_weighting") errors.push(...weightErrors(w));
  if (kind !== "retrieval_weighting" && !TARGET_RE.test(target)) errors.push("Name of the strategy: lowercase, for example strategy:topic_mix.");
  if (kind === "strategy") {
    errors.push(...tm.errors);
    warnings.push(...tm.warnings);
    if (cadence.trim() && !/^\d+$/.test(cadence.trim())) errors.push("Cadence: a whole number of posts per week (1–21).");
    else if (cadence.trim() && (Number(cadence) < 1 || Number(cadence) > 21)) errors.push("Cadence: 1–21 per week.");
    if ([...moreTopics, ...avoidTopics].some((x) => x.length < 2 || x.length > 120) || moreTopics.length > 12 || avoidTopics.length > 12) errors.push("Topics: at most 12 per list, 2–120 characters each.");
    if (tips.length > 6 || tips.some((x) => x.length < 5 || x.length > 300)) errors.push("Writing guidance: at most 6 lines, 5–300 characters each.");
  }
  if (rationale.trim().length < 3 || rationale.length > 2000) errors.push("Rationale: 3–2000 characters.");
  const targetKey = kind === "retrieval_weighting" ? "composer.weights" : target;
  const fixable = correctable(held, kind, targetKey);
  const correctsId = fixable.some((x) => x.proposal_id === corrects) ? corrects : null;
  const payload =
    kind === "retrieval_weighting"
      ? { weights: w }
      : {
            topic_mix: tm.mix,
            cadence_per_week: cadence.trim() ? Number(cadence) : null,
            ...(moreTopics.length || avoidTopics.length ? { topic_preferences: { reinforce: moreTopics, avoid: avoidTopics } } : {}),
            ...(hook ? { hook_style: hook } : {}),
            ...(tips.length ? { brief_guidance: tips } : {}),
            ...(language ? { language } : {}),
          };
  return (
    <section className="card" aria-labelledby={`${id}-h`} data-testid="learning-create">
      <div className="card-head">
        <div>
          <h2 id={`${id}-h`}>New proposal</h2>
          <p className="small muted">{level === "shared" ? "Shared (platform) scope." : "This brand only."} A proposal changes nothing until it is evaluated, approved by someone else and activated.</p>
        </div>
      </div>
      <form
        className="card-body stack"
        onSubmit={(e) => {
          e.preventDefault();
          if (errors.length || blocked) return;
          a.run(async () => {
            const r = await learningApi.create(
              { scope_level: level, tenant_id: tenant, brand_id: brand, kind, target_key: targetKey, payload, rationale: rationale.trim(), corrects_proposal_id: correctsId },
              ldKey("learning-create"),
            );
            onCreated();
            return `Proposed: ${kindText(r.kind)}, version ${r.version}. Next: run the test evaluation.`;
          });
        }}
      >
        <div className="field">
          <label htmlFor={`${id}-k`}>Kind</label>
          <select
            id={`${id}-k`}
            className="select"
            value={kind}
            onChange={(e) => {
              const k = e.target.value as Kind;
              setKind(k);
              if (k === "strategy") setTarget("strategy:topic_mix");
            }}
            data-testid="learning-kind"
          >
            <option value="retrieval_weighting">How knowledge is weighed</option>
            <option value="strategy">Content strategy</option>
          </select>
        </div>
        {kind === "retrieval_weighting" ? (
          <div className="form-grid">
            {WEIGHT_KEYS.map((k) => (
              <div key={k} className="field">
                <label htmlFor={`${id}-${k}`}>{WEIGHT_TEXT[k]}</label>
                <input id={`${id}-${k}`} className="input" inputMode="decimal" value={weights[k]} onChange={(e) => setWeights((s) => ({ ...s, [k]: e.target.value }))} data-testid={`learning-weight-${k}`} />
              </div>
            ))}
          </div>
        ) : (
          <div className="field">
            <label htmlFor={`${id}-t`}>Name of the strategy</label>
            <input id={`${id}-t`} className="input" value={target} maxLength={100} onChange={(e) => setTarget(e.target.value)} data-testid="learning-target" />
          </div>
        )}
        {kind === "strategy" ? (
          <>
            <div className="field">
              <label htmlFor={`${id}-mix`}>Share of each topic, one per line (together 1)</label>
              <textarea id={`${id}-mix`} className="textarea" value={mix} onChange={(e) => setMix(e.target.value)} placeholder={"starter_care: 0.4\nother: 0.6"} data-testid="learning-mix" />
            </div>
            <div className="field">
              <label htmlFor={`${id}-cad`}>Posts per week (optional)</label>
              <input id={`${id}-cad`} className="input" inputMode="numeric" value={cadence} onChange={(e) => setCadence(e.target.value)} />
            </div>
            <div className="form-grid">
              <div className="field">
                <label htmlFor={`${id}-more`}>More of these topics (one per line)</label>
                <textarea id={`${id}-more`} className="textarea" rows={2} value={more} onChange={(e) => setMore(e.target.value)} data-testid="learning-more" />
              </div>
              <div className="field">
                <label htmlFor={`${id}-avoid`}>Not these topics again (one per line)</label>
                <textarea id={`${id}-avoid`} className="textarea" rows={2} value={avoid} onChange={(e) => setAvoid(e.target.value)} data-testid="learning-avoid" />
              </div>
              <div className="field">
                <label htmlFor={`${id}-hook`}>Opening of a video</label>
                <select id={`${id}-hook`} className="select" value={hook} onChange={(e) => setHook(e.target.value)} data-testid="learning-hook">
                  <option value="">As it is now</option>
                  <option value="lesson">Name the lesson</option>
                  <option value="question">Ask a question</option>
                  <option value="key_fact">Start with the key fact</option>
                </select>
              </div>
              <div className="field">
                <label htmlFor={`${id}-lang`}>Applies to</label>
                <select id={`${id}-lang`} className="select" value={language} onChange={(e) => setLanguage(e.target.value)} data-testid="learning-language">
                  <option value="">Every piece of the brand</option>
                  <option value="en">English pieces only</option>
                  <option value="hi">Hindi pieces only</option>
                </select>
              </div>
            </div>
            <div className="field">
              <label htmlFor={`${id}-tips`}>Writing guidance (one per line, optional)</label>
              <textarea id={`${id}-tips`} className="textarea" rows={2} value={guidance} onChange={(e) => setGuidance(e.target.value)} data-testid="learning-guidance" />
            </div>
          </>
        ) : null}
        {fixable.length ? (
          <div className="field">
            <label htmlFor={`${id}-c`}>Corrects a HELD proposal (optional)</label>
            <select id={`${id}-c`} className="select" value={correctsId ?? ""} onChange={(e) => setCorrects(e.target.value)} data-testid="learning-corrects">
              <option value="">None</option>
              {fixable.map((x) => (
                <option key={x.proposal_id} value={x.proposal_id}>
                  v{x.version} ({x.change_control.hold_codes.join(", ") || "held"})
                </option>
              ))}
            </select>
          </div>
        ) : null}
        <div className="field">
          <label htmlFor={`${id}-r`}>Rationale</label>
          <textarea id={`${id}-r`} className="textarea" value={rationale} maxLength={2000} onChange={(e) => setRationale(e.target.value)} data-testid="learning-rationale" />
        </div>
        <FormErrors errors={errors} testId="learning-create-errors" />
        {warnings.length ? (
          <ul className="small muted" data-testid="learning-create-warnings" style={{ margin: 0, paddingLeft: "1.1rem" }}>
            {warnings.map((x, i) => (
              <li key={i}>{x}</li>
            ))}
          </ul>
        ) : null}
        <RoleNote reason={blocked} />
        <LdStatus a={a} testId="learning-create" />
        <button type="submit" className="btn btn-primary btn-sm" disabled={!!blocked || a.busy || errors.length > 0} data-testid="learning-create-submit">
          {a.busy ? "Proposing…" : "Propose"}
        </button>
        {kind === "strategy" ? <p className="small muted">Once approved and active, it steers the next pieces of this brand only: topic, opening, writing guidance and, where an automation allows it, the format.</p> : null}
      </form>
    </section>
  );
}

function FromMemory({ mode, tenant, brand, blocked, onCreated }: { mode: ApiMode; tenant: string; brand: string; blocked: string | null; onCreated: () => void }) {
  const load = useCallback(() => memoryApi.proposals(brand, tenant), [brand, tenant]);
  const mem = useSandbox<Optional<MemoryList<MemoryProposalItem>>>(mode, load);
  const a = useAction();
  const d = mem.state.data;
  const items = d && d.available ? d.data.items.filter((i) => i.kind === "reinforce_topic" || i.kind === "avoid_topic") : [];
  return (
    <section className="card" aria-labelledby="from-memory-h" data-testid="learning-from-memory">
      <div className="card-head">
        <div>
          <h2 id="from-memory-h">Seed from a memory proposal</h2>
          <p className="small muted">A brand-memory proposal (reinforce or avoid a topic) can seed a strategy proposal. The memory proposal itself stays as it is and is never applied automatically.</p>
        </div>
      </div>
      <div className="card-body stack">
        <LdStatus a={a} testId="learning-memory" />
        {mem.state.status === "error" && mem.state.error ? (
          <p className="small muted">Memory proposals: {mem.state.error.message}</p>
        ) : !d ? (
          <p className="small muted">Loading memory proposals…</p>
        ) : !d.available ? (
          <p className="small muted">Memory proposals are not available: {d.reason}.</p>
        ) : items.length === 0 ? (
          <p className="small muted" data-testid="learning-memory-empty">
            No reinforce/avoid topic proposal in this brand&apos;s memory.
          </p>
        ) : (
          <ul className="list">
            {items.map((i) => (
              <li key={i.proposal_id} className="list-row" style={{ padding: "0.45rem 0" }}>
                <div className="grow">
                  <div className="list-title">
                    {i.title} <SyntheticMark synthetic={i.synthetic} />
                  </div>
                  <div className="list-sub">
                    {humanize(i.kind)} · {humanize(i.status)} · {i.auto_apply === false ? "never put in use by itself" : `put in use by itself: ${flagText(i.auto_apply)}`}
                  </div>
                </div>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={!!blocked || a.busy}
                  onClick={() =>
                    a.run(async () => {
                      const r = await learningApi.fromMemory({ tenant_id: tenant, brand_id: brand, memory_proposal_id: i.proposal_id }, ldKey("learning-memory"));
                      onCreated();
                      return `Proposed: ${kindText(r.kind)}, version ${r.version}.`;
                    })
                  }
                  data-testid="learning-memory-seed"
                >
                  Seed strategy proposal
                </button>
              </li>
            ))}
          </ul>
        )}
        <RoleNote reason={blocked} />
      </div>
    </section>
  );
}

/** Mission 41 Lane G (finding 7): seed a strategy proposal from an approved W16 / W18 result of this brand. */
function FromExecution({ tenant, brand, blocked, onCreated }: { tenant: string; brand: string; blocked: string | null; onCreated: () => void }) {
  const id = useId();
  const [executionId, setExecutionId] = useState("");
  const [mix, setMix] = useState("");
  const [cadence, setCadence] = useState("");
  const [note, setNote] = useState("");
  const a = useAction();
  const f = fromExecutionForm({ executionId, mix, cadence, note });
  return (
    <section className="card" aria-labelledby={`${id}-h`} data-testid="learning-from-execution">
      <div className="card-head">
        <div>
          <h2 id={`${id}-h`}>Seed from an approved analytics report</h2>
          <p className="small muted">
            A performance report or an improvement proposal of this brand that a second person approved can start one strategy proposal. The system adds the citation (the report, its decision and its sources); the topic mix is yours. It stays a proposal: the test evaluation and an independent approval still apply.
          </p>
        </div>
      </div>
      <form
        className="card-body stack"
        onSubmit={(e) => {
          e.preventDefault();
          if (!f.body || blocked) return;
          const body = f.body;
          a.run(async () => {
            const r = await learningApi.fromExecution({ tenant_id: tenant, brand_id: brand, ...body }, ldKey("learning-execution"));
            onCreated();
            return `Proposed: ${kindText(r.kind)}, version ${r.version}, ${seedSourceText(r.payload) ?? "cites the report"}. One proposal per report: a repeat returns this same proposal.`;
          });
        }}
      >
        <div className="field">
          <label htmlFor={`${id}-x`}>Number of the report&apos;s run</label>
          <input id={`${id}-x`} className="input" value={executionId} maxLength={36} onChange={(e) => setExecutionId(e.target.value)} data-testid="learning-execution-id" />
        </div>
        <div className="field">
          <label htmlFor={`${id}-mix`}>Share of each topic, one per line (together 1)</label>
          <textarea id={`${id}-mix`} className="textarea" value={mix} onChange={(e) => setMix(e.target.value)} placeholder={"squat_basics: 0.5\nother: 0.5"} data-testid="learning-execution-mix" />
        </div>
        <div className="field">
          <label htmlFor={`${id}-cad`}>Posts per week (optional)</label>
          <input id={`${id}-cad`} className="input" inputMode="numeric" value={cadence} onChange={(e) => setCadence(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-n`}>Note (optional, added to the rationale)</label>
          <input id={`${id}-n`} className="input" value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
        </div>
        <FormErrors errors={f.errors} testId="learning-execution-errors" />
        {f.warnings.length ? (
          <ul className="small muted" style={{ margin: 0, paddingLeft: "1.1rem" }}>
            {f.warnings.map((x, i) => (
              <li key={i}>{x}</li>
            ))}
          </ul>
        ) : null}
        <RoleNote reason={blocked} />
        <LdStatus a={a} testId="learning-execution" />
        <button type="submit" className="btn btn-sm" disabled={!!blocked || a.busy || !f.body} data-testid="learning-execution-submit">
          {a.busy ? "Seeding…" : "Seed strategy proposal"}
        </button>
      </form>
    </section>
  );
}
