"use client";

/**
 * /intelligence/why: "Why this topic" for one Central Brain execution (Mission 41 Lane D, operator-approved beyond
 * RC4; sandbox, pre-T00). The Central Brain records, per execution and step, every knowledge reference it used
 * (level, item, node, source, permission basis, freshness, whether it may support a claim). This page shows those
 * references and the backend's deterministic rationale (no model writes it). GET
 * /category-knowledge/executions/{execution_id}/why?brand_id&tenant_id: only principals of the execution's own client
 * and brand see it (row-level security answers "not found" for anything else). Shared items show their node and
 * source, never their text (another client may be the origin); brand memory titles are withheld from client viewers.
 * The panel is exported for reuse in an execution detail page.
 */
import { useSearchParams } from "next/navigation";
import { useCallback, useId, useState } from "react";
import type { ExecutionPage, WhyClientVoiceOut, WhyInfluenceOut, WhyThisTopic } from "../../contracts/generated";
import { UUID_RE, clientKnowledgeApi, countOf, groupReferences, joinUses, knowledgeFreshnessText, knowledgeFreshnessTone, levelTitle, referenceTitle, usageText } from "../../lib/category-intel";
import { formatUtc, humanize, shortId, workTitle } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { countText } from "../../lib/reported";
import { executionsApi } from "../../lib/executions-client";
import { flowState } from "../../lib/flow-graph";
import { useSandbox } from "../../lib/use-sandbox";
import { ConnectedOnly, ScopeBar, useWorkspaceScope } from "../m37/common";
import { ContextPassports } from "../m45/ContextPassport";
import { EmptyState, KpiCard } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { SeasonMark, useSeasons } from "../m45/Season";
import { LabelLine, LdHeader, LevelBadge, NoBrandInScope, SyntheticMark, ToneBadge } from "./common";

function Header() {
  return (
    <LdHeader
      area="client"
      title="Why this topic"
      subtitle="Why a topic was chosen: the knowledge that was used for it, step by step, with its source and age."
    />
  );
}

/** The runs of one brand that have such a record: an automation's own run is only the frame around its piece. */
const RUNS = { kind: "", state: "", workflow: "", role_id: "", since: "", until: "", q: "", include_children: true, cursor: null };
const NONE: ExecutionPage = { counts: [], items: [], next_cursor: null };

/** The piece that the address names. From the router: after a click on a link the window still shows the old address. */
function useNamedExecution(): string {
  const v = useSearchParams()?.get("execution_id") ?? "";
  return UUID_RE.test(v) ? v : "";
}

export function WhyThisTopicView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="Why this topic" />
      </>
    );
  return <Connected mode={mode} />;
}

function Connected({ mode }: { mode: ApiMode }) {
  const scope = useWorkspaceScope(mode);
  const asked = useNamedExecution();
  const [picked, setChosen] = useState<string | null>(null);
  const chosen = picked ?? asked;
  const [typed, setTyped] = useState("");
  const id = useId();
  const brand = scope.brandId;
  const tenant = scope.tenantId;
  const named = scope.tenantParam;
  const loadRuns = useCallback(() => (brand ? executionsApi.history({ ...RUNS, tenant_id: named, brand_id: brand }) : Promise.resolve(NONE)), [brand, named]);
  const runs = useSandbox<ExecutionPage>(mode, loadRuns);
  return (
    <ResourceGate resources={[scope.ctx]} header={<Header />} loadingLabel="Loading your memberships…" rows={1}>
      {() => {
        const recent = (runs.state.data?.items ?? []).filter((r) => r.kind !== "automation" && r.brand_id === brand).slice(0, 25);
        return (
          <>
            <Header />
            <ScopeBar scope={scope} testId="why-scope" />
            {!tenant || !brand ? (
              <NoBrandInScope scope={scope} testId="why-no-brand" />
            ) : (
              <div className="grid grid-main section" style={{ alignItems: "start" }}>
                <section className="card" aria-labelledby={`${id}-h`}>
                  <div className="card-head">
                    <h2 id={`${id}-h`}>Pieces and tasks of this brand</h2>
                  </div>
                  <div className="card-body stack">
                    {runs.state.status === "error" && runs.state.error ? (
                      <p className="small muted" data-testid="why-runs-error">
                        The list could not be read, or your role may not see it. You can still open one piece by its number.
                      </p>
                    ) : !runs.state.data ? (
                      <p className="small muted">Loading the latest pieces…</p>
                    ) : recent.length === 0 ? (
                      <p className="small muted" data-testid="why-runs-empty">
                        Nothing was made for this brand yet.
                      </p>
                    ) : (
                      <ul className="list" data-testid="why-runs">
                        {recent.map((r) => (
                          <li key={r.id} className="list-row" style={{ padding: "0.4rem 0" }}>
                            <button type="button" className="btn btn-ghost btn-sm grow" style={{ justifyContent: "flex-start" }} aria-pressed={chosen === r.id} onClick={() => setChosen(r.id)} data-testid="why-run">
                              <span className="list-title">
                                {workTitle(r.title)}
                              </span>
                            </button>
                            <span className="small muted">
                              {flowState(r.state).label} · {formatUtc(r.created_at)}
                            </span>
                          </li>
                        ))}
                      </ul>
                    )}
                    <form
                      className="stack"
                      onSubmit={(e) => {
                        e.preventDefault();
                        if (UUID_RE.test(typed.trim())) setChosen(typed.trim());
                      }}
                    >
                      <label className="small" htmlFor={`${id}-x`}>
                        Number of a piece or task
                      </label>
                      <input id={`${id}-x`} className="input" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="00000000-0000-0000-0000-000000000000" data-testid="why-execution-input" />
                      <button type="submit" className="btn btn-sm" disabled={!UUID_RE.test(typed.trim())} data-testid="why-execution-open">
                        Explain
                      </button>
                    </form>
                  </div>
                </section>
                {chosen ? (
                  <WhyThisTopicPanel key={`${tenant}|${brand}|${chosen}`} mode={mode} tenantId={tenant} brandId={brand} executionId={chosen} />
                ) : (
                  <section className="card card-pad">
                    <EmptyState icon="info" title="Choose a piece to see why it has this subject" testId="why-choose" />
                  </section>
                )}
              </div>
            )}
            <LabelLine />
          </>
        );
      }}
    </ResourceGate>
  );
}

/** Mission 44: what earlier results and approved learning did to this piece. */
function Influence({ x }: { x: WhyInfluenceOut }) {
  const summary = x.effect && typeof x.effect.summary === "string" ? x.effect.summary : null;
  return (
    <div className="stack" data-testid="why-influence" data-changed={x.changed.join(",")}>
      <h3 className="small" style={{ margin: 0 }}>
        What the brand knows by now {x.changed.length ? `changed: ${x.changed.join(", ")}` : "changed nothing here"}
      </h3>
      {summary ? (
        <p className="small" style={{ margin: 0 }}>
          {summary}
        </p>
      ) : null}
      <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>
        {x.learning.map((l) => (
          <li key={l.ref}>
            {l.target_key ?? l.ref} (used for {l.uses?.join(", ") || "context"}): {l.basis_label} <SyntheticMark synthetic={l.synthetic ?? null} />
          </li>
        ))}
        {x.hook_style ? <li>Opening style: {humanize(x.hook_style)}</li> : null}
        {(x.writing_guidance ?? []).map((g) => (
          <li key={g}>Writing guidance: {g}</li>
        ))}
        {x.measured_results.length ? <li>Measured earlier pieces used: {x.measured_results.length}</li> : null}
        {(x.signals ?? []).map((s) => (
          <li key={`${s.run_id}|${s.topic}`} data-testid="why-signal">Approved signal: {s.topic}, counts until {formatUtc(s.expires_at)}</li>
        ))}
        {(x.plans ?? []).map((p) => (
          <li key={p.ref} data-testid="why-plan">
            Planned: {p.says} <span className="muted">(source: {p.source}; approved by {p.approved_by})</span>
          </li>
        ))}
        {x.synthetic_numbers_ignored ? <li>Numbers from test data left out: {x.synthetic_numbers_ignored}</li> : null}
      </ul>
    </div>
  );
}

const VOICE_LABEL: Record<string, string> = {
  tone: "Tone",
  brand_voice: "Voice",
  audience: "Written for",
  words: "Words of the brand",
  promise: "What people get from this channel",
  rhythm: "How often this channel posts",
  series: "Series of this channel",
};

/** What the client said about its content, what was followed and what was not (stored with the piece). */
function ClientVoice({ x }: { x: WhyClientVoiceOut }) {
  return (
    <div className="stack" data-testid="why-voice">
      <h3 className="small" style={{ margin: 0 }}>
        What the client said about its content
      </h3>
      <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>
        {x.settings.map((s) => (
          <li key={s.name ?? s.text}>
            {VOICE_LABEL[s.name ?? ""] ?? humanize(s.name ?? "setting")}: {s.text} <span className="muted">({s.source})</span>
          </li>
        ))}
        {x.wishes.map((w) => (
          <li key={w.text} data-testid="why-wish">
            Wish: {w.text} <span className="muted">({w.source})</span>
          </li>
        ))}
        {x.not_followed.map((w, i) => (
          <li key={`${i}-${w.text}`} data-testid="why-wish-refused">
            Not followed: {w.text.replace(/[.।]$/, "") || "a line with a secret in it"}. <span className="muted">Why: {w.why}.</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function WhyThisTopicPanel({ mode, tenantId, brandId, executionId }: { mode: ApiMode; tenantId: string | null; brandId: string; executionId: string }) {
  const load = useCallback(() => clientKnowledgeApi.why(executionId, brandId, tenantId), [executionId, brandId, tenantId]);
  const why = useSandbox<WhyThisTopic>(mode, load);
  const w = why.state.data;
  const seasons = useSeasons(mode, brandId, w?.topic ? [w.topic] : [], tenantId);
  if (why.state.status === "error" && why.state.error) {
    const e = why.state.error;
    return (
      <section className="card card-pad" data-testid="why-panel" data-state={e.status === 404 ? "NOT_FOUND" : e.status === 403 ? "FORBIDDEN" : "ERROR"}>
        <p className="small" style={{ margin: 0 }}>
          {e.status === 404
            ? "This piece was not found in this brand."
            : e.status === 403
              ? "Your role may not see this. Only people of this client and brand can."
              : "What was used could not be loaded."}{" "}
          {e.message} (<code>{e.error_code}</code>)
          {e.status !== 403 && e.status !== 404 ? (
            <>
              {" "}
              <button type="button" className="btn btn-sm" onClick={why.retry}>
                Retry
              </button>
            </>
          ) : null}
        </p>
      </section>
    );
  }
  if (!w)
    return (
      <section className="card card-pad">
        <p className="muted" role="status">
          <span className="spinner" aria-hidden="true" /> Loading what was used…
        </p>
      </section>
    );
  const groups = groupReferences(w.references).map((g) => ({ level: g.level, refs: joinUses(g.refs) }));
  return (
    <section className="card" aria-labelledby="why-h" data-testid="why-panel" data-state="OK" data-references={w.references.length}>
      <div className="card-head">
        <div>
          <h2 id="why-h">
            {w.topic ? <>Topic: {w.topic}</> : "Topic not recorded"} <SyntheticMark synthetic={w.synthetic} />
          </h2>
          {w.topic ? <SeasonMark seasons={seasons} subject={w.topic} long /> : null}
          <p className="small muted">
            {humanize(w.status)} · number <code title={w.execution_id}>{shortId(w.execution_id)}</code>
          </p>
        </div>
      </div>
      <div className="card-body stack">
        <div className="notice info" data-testid="why-rationale">
          <div>
            <strong>Rationale</strong> ({w.rationale_method}): {w.rationale}
          </div>
        </div>
        {w.selected ? (
          <p className="small" data-testid="why-selected">
            Selected idea: <strong>{typeof w.selected.title === "string" ? w.selected.title : "title not reported"}</strong>
            {typeof w.selected.selection_reason === "string" ? <> — {w.selected.selection_reason}</> : null}
          </p>
        ) : null}
        {w.influence ? <Influence x={w.influence} /> : null}
        {w.client_voice ? <ClientVoice x={w.client_voice} /> : null}
        <ContextPassports mode={mode} tenantId={tenantId} brandId={brandId} executionId={executionId} />
        <div className="grid grid-kpi">
          <KpiCard icon="layers" label="Found for this piece" value={countText(countOf(w.counts, "context"))} />
          <KpiCard icon="file" label="Given to a step" value={countText(countOf(w.counts, "provided"))} />
          <KpiCard icon="check" label="Cited by a step" value={countText(countOf(w.counts, "cited"))} />
        </div>
        {groups.length === 0 ? (
          <EmptyState icon="search" title="No knowledge was used for this piece." testId="why-empty">
            Neither knowledge of the industry nor the memory of the brand was used.
          </EmptyState>
        ) : (
          groups.map((g) => (
            <div key={g.level} className="stack" data-testid="why-group" data-level={g.level}>
              <h3 className="small" style={{ margin: 0 }}>
                <LevelBadge level={g.level} /> {g.refs.length} {g.refs.length === 1 ? "use" : "uses"}
              </h3>
              <div className="table-wrap fits">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th scope="col">Item</th>
                      <th scope="col">Used for</th>
                      <th scope="col">Use</th>
                      <th scope="col">Source</th>
                      <th scope="col">Freshness</th>
                    </tr>
                  </thead>
                  <tbody>
                    {g.refs.map((r) => (
                      <tr key={`${r.item_ref}|${r.usage}|${r.claim_support}`} data-testid="why-ref" data-usage={r.usage}>
                        <th scope="row" className="cell-title">
                          {referenceTitle(r)} <SyntheticMark synthetic={r.synthetic} />
                          <div className="cell-sub">{r.node_path ?? levelTitle(r.level)}</div>
                        </th>
                        <td className="small" data-label="Used for"><div>
                          {r.purposes.map((p) => humanize(p)).join(", ")}
                          {r.steps > 1 ? <div className="cell-sub">in {r.steps} steps</div> : null}
                        </div></td>
                        <td className="small" data-label="Use"><div>
                          {usageText(r.usage)}
                          <div className="cell-sub">{r.claim_support ? "may support a claim" : "context only"}</div>
                        </div></td>
                        <td className="small" data-label="Source"><div>
                          {r.source_label ?? "not reported"}
                          <div className="cell-sub">
                            {humanize(r.source_kind ?? "")} · {humanize(r.permission_basis ?? "not reported")}
                          </div>
                        </div></td>
                        <td data-label="Freshness">
                          <ToneBadge tone={knowledgeFreshnessTone(r.freshness)}>{knowledgeFreshnessText(r.freshness)}</ToneBadge>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ))
        )}
      </div>
    </section>
  );
}
