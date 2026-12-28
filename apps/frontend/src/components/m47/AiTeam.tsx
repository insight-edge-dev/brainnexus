"use client";

/** The twelve responsibilities of the AI agents: what each does, may and may not do, and what it really did. Without a record it says so. */
import type { AiResponsibility, AiResponsibilityList, ReleaseAgentLook, ReleaseLooksList } from "../../contracts/generated";
import { SAID, aiGovernanceApi } from "../../lib/ai-governance-client";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { Card } from "../m45/GuardianFrame";
import { EmptyState } from "../ui/primitives";

const STATE = { works: ["ok", "Works"], problem: ["warn", "Needs a look"], no_record: ["idle", "No record yet"] } as const;

export function AiTeam({ mode }: { mode: ApiMode }) {
  const s = useSandbox<AiResponsibilityList>(mode, aiGovernanceApi.team);
  return (
    <Card id="ai-team" title="The AI agents and their duties" sub="Agents check, hold and warn. Money, rights and the separation of clients are kept by fixed rules that no agent can change.">
      <SectionGate state={s.state} retry={s.retry} what="The agents" testId="ai-team-state" rows={4}>
        {(d) => (
          <>
            <p className="small" style={{ margin: 0 }} data-testid="ai-team-counts">
              {d.counts_as_check ? "A clean check by the three agents takes the place of the individual look at a routine piece. No agent hears a voice: one person listens to each spoken piece." : "The agents prepare each piece, and a person confirms it. That changes only when part 4 below is in force."}{" "}
              {d.disagreements ? `In the last ${d.days} days the agents did not agree about ${d.disagreements} ${d.disagreements === 1 ? "piece" : "pieces"}; those waited for a person.` : ""}
            </p>
            <ul className="list" data-testid="ai-team">{d.items.map((x) => <Agent key={x.key} x={x} days={d.days} />)}</ul>
            <p className="small muted" style={{ margin: 0 }}>No agent decides: {d.never_decided_by_ai.join("; ")}.</p>
          </>
        )}
      </SectionGate>
    </Card>
  );
}

function Agent({ x, days }: { x: AiResponsibility; days: number }) {
  const [tone, word] = STATE[x.state];
  const line = (t: string, v: string) => [<dt key={t}>{t}</dt>, <dd key={`${t}v`}>{v}</dd>];
  return (
    <li className="list-row" data-testid={`ai-agent-${x.key}`} data-state={x.state}>
      <div className="grow stack" style={{ minWidth: 0, gap: "0.35rem" }}>
        <div className="list-title" style={{ whiteSpace: "normal" }}>{x.title} <span className={`badge badge-${tone}`}>{word}</span></div>
        <div className="list-sub" style={{ whiteSpace: "normal" }}>{x.does}</div>
        <div className="small">
          {x.done ? `${x.done} records in ${days} days, ${x.held} of them held. ` : x.checks_known ? "Its checks run. " : "It has not worked here yet. "}
          {x.simulated ? `${x.simulated} were made by a stand-in and are no real check. ` : ""}
          {x.checks_failed.length ? `Needs a look: ${x.checks_failed.join(", ")}. ` : ""}
          {x.last_at ? `Last: ${formatUtc(x.last_at)}.` : ""}
        </div>
        <details className="small">
          <summary>What it may do</summary>
          <dl className="kv small">
            {line("Agent", x.agent)}{line("May", x.may)}{line("Is given", x.given)}{line("Gives back", x.gives)}{line("Knows", x.knows)}{line("Passes on to a person", x.passes_on)}
            {line("Instructions", x.instructions.length ? `Version ${x.instructions.map((i) => i.split(" ").pop()).join(" and ")}` : "Fixed rules only")}
            {x.checks.length ? line("Its checks", x.checks.join(", ")) : null}
          </dl>
        </details>
      </div>
    </li>
  );
}

export function ReleaseLooks({ mode }: { mode: ApiMode }) {
  const s = useSandbox<ReleaseLooksList>(mode, aiGovernanceApi.releases);
  const a = useAction();
  return (
    <Card id="release-looks" title="Agents look at each version of the software" sub="Three agents, each on its own, read every changed line. They only read. People still decide about a release.">
      <ActionStatus a={a} testId="release-looks" />
      <SectionGate state={s.state} retry={s.retry} what="The versions" testId="release-looks-state">
        {(d) => d.items.length ? (
          <ul className="list">
            {d.items.map((r) => (
              <li key={r.change_id} className="list-row" data-testid="release-look" style={{ flexWrap: "wrap", alignItems: "flex-start" }}>
                <div className="grow stack" style={{ minWidth: 0, flexBasis: 260, gap: "0.5rem" }}>
                  <div className="list-title" style={{ whiteSpace: "normal" }}>Version {r.commit.slice(0, 8)}, {formatUtc(r.at)}</div>
                  <div className="list-sub" style={{ whiteSpace: "normal" }}>{r.files} changed files. {r.kinds.join(", ").replace(/_/g, " ")}</div>
                  {r.reviews.map((x) => <OneLook key={x.role} x={x} />)}
                </div>
                {r.reviews.some((x) => x.result === "missing" || x.result === "no_answer") ? <button type="button" className="btn btn-sm" disabled={a.busy} data-testid="release-look-now" onClick={() => void a.run(async () => { await aiGovernanceApi.look(r.change_id); s.refresh(); return "The agents answered."; })}>{a.busy ? "They are reading…" : "Ask them now"}</button> : null}
              </li>
            ))}
          </ul>
        ) : <EmptyState icon="shield" title="No version to look at">A version appears here when it is offered to this server with its changes.</EmptyState>}
      </SectionGate>
    </Card>
  );
}

function OneLook({ x }: { x: ReleaseAgentLook }) {
  const [tone, word] = SAID[x.result];
  return (
    <div className="stack small" style={{ gap: "0.25rem" }} data-testid={`release-look-${x.role}`} data-result={x.result}>
      <div><strong>{x.title}</strong> <span className={`badge badge-${tone}`}>{word}</span>{x.simulated ? <> <span className="badge badge-warn">Stand-in, no real look</span></> : null}</div>
      <div style={{ overflowWrap: "anywhere" }}>{x.findings}</div>
      {x.found.length ? <ul style={{ margin: 0, paddingLeft: "1.1rem" }}>{x.found.map((f, i) => <li key={i} style={{ overflowWrap: "anywhere" }}>{f.what}: {f.excerpt}</li>)}</ul> : null}
      {x.evidence.length ? <details><summary>What it looked at ({x.evidence.length})</summary><ul style={{ margin: 0, paddingLeft: "1.1rem" }}>{x.evidence.map((e) => <li key={e} style={{ overflowWrap: "anywhere" }}>{e}</li>)}</ul></details> : null}
      {x.uncertainty ? <div className="muted">{x.uncertainty}</div> : null}
    </div>
  );
}
