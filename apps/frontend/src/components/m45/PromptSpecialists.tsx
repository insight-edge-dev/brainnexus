"use client";

/**
 * Specialists for instructions on /prompts (Mission 45): a person asks about a sent version, the fitting one is chosen by the
 * agent of the instruction and by how much each was asked. The answer is advice; the approval stays with another person.
 */
import type { PromptSpecialists as View, SpecialistAdvice } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import { ToneBadge } from "../m41ld/common";
import { DataTable } from "../ui/kit";

const RESULT: Record<SpecialistAdvice["result"], { tone: "ok" | "warn" | "bad" | "idle"; text: string }> = {
  fine: { tone: "ok", text: "Nothing to add" },
  could_be_better: { tone: "warn", text: "Could be better" },
  problem: { tone: "bad", text: "Look at this first" },
  no_answer: { tone: "idle", text: "No answer possible" },
};

function Lines({ title, items }: { title: string; items: string[] }) {
  return items.length ? (
    <div>
      <strong className="small">{title}</strong>
      <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>{items.map((x) => <li key={x}>{x}</li>)}</ul>
    </div>
  ) : null;
}

/** The answer about one sent version, or the button that asks for it. */
export function SpecialistOf({ view, executionId, busy, onAsk }: { view: View; executionId: string; busy: boolean; onAsk: () => void }) {
  const a = view.advice.find((x) => x.execution_id === executionId);
  if (!a)
    return view.can_ask ? (
      <div className="btn-row">
        <button type="button" className="btn btn-sm" disabled={busy} onClick={onAsk} data-testid="specialist-ask">Ask a specialist</button>
        <span className="small muted">The one who looks after this agent answers at once. It costs nothing and approves nothing.</span>
      </div>
    ) : null;
  return (
    <div className="card card-pad stack" style={{ gap: "0.5rem" }} data-testid="specialist-advice" data-result={a.result}>
      <div className="row" style={{ justifyContent: "space-between", gap: "0.75rem", flexWrap: "wrap" }}>
        <strong>{a.specialist}</strong>
        <ToneBadge tone={RESULT[a.result].tone}>{RESULT[a.result].text}</ToneBadge>
      </div>
      <p className="small muted" style={{ margin: 0 }}>{a.chosen_because} Asked on {formatUtc(a.asked_at)}. Advice only: another person still decides.</p>
      <Lines title="Problems" items={a.problems} />
      <Lines title="The instruction does not mention" items={a.missing} />
      <Lines title="It mentions" items={a.good} />
    </div>
  );
}

export function SpecialistLoad({ view }: { view: View }) {
  return (
    <details data-testid="specialist-load">
      <summary className="small">The specialists and how much they were asked</summary>
      <p className="small muted">They are shared by all instructions of this brand and answer inside the request, so nobody waits. When two fit, the one asked less often in the last 30 days answers.{view.available ? "" : " Here they cannot be asked yet: their place in the work is not decided."}</p>
      <DataTable
        caption="Specialists" rows={view.specialists} rowKey={(x) => x.role_id} testId="specialist" none={null}
        columns={[
          { id: "n", head: "Specialist", cell: (x) => x.name },
          { id: "l", head: "Looks after", wide: true, cell: (x) => (x.looks_after.length ? x.looks_after.join(", ") : "Every agent without a specialist of its own") },
          { id: "c", head: "Asked in 30 days", cell: (x) => x.asked_30_days },
          { id: "t", head: "Asked last", cell: (x) => (x.last_asked_at ? formatUtc(x.last_asked_at) : "never") },
        ]}
      />
    </details>
  );
}
