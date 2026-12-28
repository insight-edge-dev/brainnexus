"use client";

/** Mission 45: the Context Passports of one run. What each agent was given, from where, and how it stands today. */
import { useCallback } from "react";
import type { ContextPassport as Passport, ContextPassportList } from "../../contracts/generated";
import { NOW_TONE, USE_TEXT, intelApi } from "../../lib/intelligence-use";
import { formatUtc, shortId } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { LevelBadge, SyntheticMark, ToneBadge } from "../m41ld/common";
import { AiWaits } from "./AiUse";
import { Evaluate } from "./RoleExamples";

export function ContextPassports({ mode, tenantId, brandId, executionId }: { mode: ApiMode; tenantId: string | null; brandId: string; executionId: string }) {
  const load = useCallback(() => intelApi.contexts(executionId, brandId, tenantId), [executionId, brandId, tenantId]);
  const list = useSandbox<ContextPassportList>(mode, load);
  const { data, status, error } = list.state;
  return (
    <section className="stack" data-testid="passports" aria-labelledby="passports-h">
      <h3 id="passports-h" style={{ margin: 0 }}>
        What each agent was given
      </h3>
      {status === "error" && error ? (
        <p className="small" data-testid="passports-error" style={{ margin: 0 }}>
          {error.status === 403 ? "Only the team of the platform sees how the agents work." : <>The records could not be loaded. {error.message} </>}
          {error.status === 403 ? null : (
            <button type="button" className="btn btn-sm" onClick={list.retry}>
              Try again
            </button>
          )}
        </p>
      ) : !data ? (
        <p className="muted" role="status">
          Loading the records…
        </p>
      ) : data.items.length === 0 ? (
        <p className="small muted" data-testid="passports-empty" style={{ margin: 0 }}>
          No record: this run was made before the agents kept one, or it stopped before an agent worked.
        </p>
      ) : (
        data.items.map((p) => <Card key={p.context_id} p={p} brand={brandId} run={executionId} say={!!data.may_evaluate} />)
      )}
    </section>
  );
}

const EXAMPLES: Record<NonNullable<Passport["examples"]>["use"], string> = {
  given: "The model read both before it wrote.",
  rules: "This step works by written rules, so nothing reads them here. An automatic test holds the rules to them.",
  withheld: "They were not shown to a model, because a person does not agree with one of them.",
};

function Card({ p, brand, run, say }: { p: Passport; brand: string; run: string; say: boolean }) {
  const x = p.examples;
  const used = p.entries.filter((e) => e.use !== "found");
  const changed = [...used, ...p.own].filter((e) => e.now !== "in_use").length;
  const nothing = used.length + p.own.length + p.market.length + p.learning.length + p.results.length + (p.plans ?? []).length === 0;
  return (
    <details className="card" data-testid="passport" data-role={p.role_id} data-entries={used.length}>
      <summary className="card-head" style={{ cursor: "pointer" }}>
        <span>
          <strong>{p.role_name}</strong> <span className="small muted">{p.task}</span>
        </span>
        <span className="small">
          {used.length + p.own.length} {used.length + p.own.length === 1 ? "entry" : "entries"}
          {p.voice_version ? " · brand voice" : ""}
          {p.learning.length ? " · approved learning" : ""} {changed ? <ToneBadge tone="warn">{changed} changed since</ToneBadge> : null}
        </span>
      </summary>
      <div className="card-body stack">
        {p.entries.length ? (
          <div className="table-wrap fits">
            <table className="data-table">
              <caption className="sr-only">Knowledge given to {p.role_name}</caption>
              <thead>
                <tr>
                  <th scope="col">Knowledge</th>
                  <th scope="col">Use and state today</th>
                </tr>
              </thead>
              <tbody>
                {p.entries.map((e) => (
                  <tr key={e.ref} data-testid="passport-entry" data-use={e.use} data-now={e.now}>
                    <th scope="row" className="cell-title">
                      <LevelBadge level={e.level} /> {e.title ?? "Entry of the shared industry knowledge"} <SyntheticMark synthetic={e.synthetic} />
                      {e.node_path ? <div className="cell-sub">{e.node_path}</div> : null}
                      <div className="cell-sub">
                        {e.version ? `Version ${e.version}` : "Version not recorded"}, {e.age_days == null ? "age not recorded" : e.age_days === 0 ? "from the same day" : `${e.age_days} days old then`}
                      </div>
                      {e.why ? <div className="cell-sub">{e.why}</div> : null}
                    </th>
                    <td className="small" data-label="Use and state today"><div>
                      {USE_TEXT[e.use]}
                      {e.approved ? null : <div className="cell-sub">not approved, so no fact of the piece</div>}
                      <br />
                      <ToneBadge tone={NOW_TONE[e.now]}>{e.now_text}</ToneBadge>
                    </div></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
        {p.own.length ? (
          <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }} aria-label="From the brand's memory">
            {p.own.map((o, i) => (
              <li key={`${i}-${o.title}`}>
                Brand memory: {o.title ?? "entry"} <ToneBadge tone={NOW_TONE[o.now]}>{o.now_text}</ToneBadge>
              </li>
            ))}
          </ul>
        ) : null}
        {nothing ? (
          <p className="small" style={{ margin: 0 }}>
            Nothing stored fitted this task, so the agent worked with the fixed rules alone.
          </p>
        ) : null}
        {p.missing.length ? (
          <p className="small" data-testid="passport-missing" style={{ margin: 0 }}>
            On its list, but nothing was stored: {p.missing.join(", ")}.
          </p>
        ) : null}
        <AiWaits n={p.market_waiting ?? 0} testId="passport-waiting" />
        <dl className="kv">
          <dt>Knowledge read</dt>
          <dd>{formatUtc(p.read_at)}</dd>
          <dt>Found by</dt>
          <dd>{p.search ?? "no search was needed"}</dd>
          <dt>Instruction</dt>
          <dd>
            {p.instruction ?? "fixed steps, no model instruction"}
            {p.instruction ? (p.instruction_version ? <> with approved version <code>{p.instruction_version.split("@").pop()}</code></> : ", fixed rules only") : null}
          </dd>
          <dt>Written by</dt>
          <dd>{p.answered_by === "provider" ? "a model" : p.answered_by ? "the written rules (no model was asked)" : "not recorded"}</dd>
          {x ? (
            <>
              <dt>Good and bad example</dt>
              <dd data-testid="passport-examples" data-use={x.use}>
                {EXAMPLES[x.use]}
                {x.good ? <div className="cell-sub">Good: {x.good}</div> : null}
                {x.bad ? <div className="cell-sub">Bad: {x.bad}</div> : null}
                {x.same_wording ? null : <div className="cell-sub">They were written anew since this run.</div>}
              </dd>
            </>
          ) : null}
          <dt>Brand voice</dt>
          <dd>{p.voice_version ? <>version <code>{shortId(p.voice_version, 8)}</code></> : "none stored, or not needed by this agent"}</dd>
          {p.language_guide ? (
            <>
              <dt>Language guide</dt>
              <dd data-testid="passport-guide">{p.language_guide.name}, version <code>{shortId(p.language_guide.version, 8)}</code></dd>
            </>
          ) : null}
          {p.rules_version ? (
            <>
              <dt>Rules of the brand</dt>
              <dd>version {p.rules_version}</dd>
            </>
          ) : null}
          {p.learning.length ? (
            <>
              <dt>Approved learning</dt>
              <dd>{p.learning.map((l) => `version ${l.version ?? "not recorded"}${l.synthetic ? " (practice data)" : ""}`).join(", ")}</dd>
            </>
          ) : null}
          {p.market.length ? (
            <>
              <dt>Market</dt>
              <dd>
                {p.market.length} {p.market.length === 1 ? "record" : "records"} of competitors and signals
                {p.market.every((m) => m.synthetic) ? " (practice data)" : ""}
              </dd>
            </>
          ) : null}
          {p.results.length ? (
            <>
              <dt>Measured results</dt>
              <dd>{p.results.map((r) => r.topic).join(", ")}</dd>
            </>
          ) : null}
          {(p.plans ?? []).length ? (
            <>
              <dt>Calendar and search words</dt>
              <dd data-testid="passport-plans">
                {(p.plans ?? []).map((x) => (
                  <div key={x.ref}>
                    {x.says}
                    {x.use === "found" ? " (known, not used for this task)" : ""}
                    <div className="cell-sub">
                      Source: {x.source}. Approved by {x.approved_by}.
                    </div>
                  </div>
                ))}
              </dd>
            </>
          ) : null}
          <dt>Allowed by</dt>
          <dd>
            {p.allowed_by.grants ? "the client's permission to use its own knowledge" : "no permission for the client's own knowledge"}
            {p.allowed_by.niches.length ? `; niches: ${p.allowed_by.niches.join(", ")}` : ""}
          </dd>
          <dt>Workflow</dt>
          <dd>{p.workflow}</dd>
          <dt>Check sum</dt>
          <dd>
            <code title={p.sha256}>{shortId(p.sha256, 12)}</code>
          </dd>
        </dl>
        {x?.same_wording && say ? <Evaluate roleId={p.role_id} sha={x.sha256} brand={brand} scopes={["brand"]} run={run} /> : null}
      </div>
    </details>
  );
}
