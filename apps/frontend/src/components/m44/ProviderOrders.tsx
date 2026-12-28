import type { StepRequest } from "../../contracts/generated";
import { usdText } from "../../lib/executions-client";
import { formatTimeUtc, humanize } from "../../lib/format";
import { StateChip } from "../m43/ExecutionHistoryView";

/** The orders of one run or step to its providers: what, why this engine, what was passed over, and the money. */
export function ProviderOrders({ orders, money }: { orders: readonly StepRequest[]; money: boolean }) {
  return (
    <ul className="ex-orders" data-testid="provider-orders">
      {orders.map((r, i) => (
        <Order key={`${r.need_id}-${i}`} r={r} money={money} />
      ))}
    </ul>
  );
}

function Order({ r, money }: { r: StepRequest; money: boolean }) {
  return (
    <li data-testid="ex-order" data-state={r.state}>
      <div className="row" style={{ justifyContent: "space-between", gap: "0.5rem" }}>
        <strong>{humanize(r.role)}</strong>
        <StateChip state={r.state} />
      </div>
      <div className="small">
        {[r.provider, r.model, r.engine ? `engine ${humanize(r.engine)}` : null].filter(Boolean).join(" · ")}
        {r.real ? "" : " · no metered request recorded"}
      </div>
      {r.reasons.length ? <div className="small">Chosen because: {r.reasons.join("; ")}</div> : null}
      {r.passed_over.length ? <div className="small muted">Not chosen: {r.passed_over.map((x) => `${humanize(x.engine)} (${x.reason})`).join("; ")}</div> : null}
      {r.note ? <div className="small">{r.note}</div> : null}
      <div className="small muted">
        {money ? `Cost: ${usdText(r.cost_microcredits)}${r.cost_status === "ESTIMATED" ? " (estimated)" : ""}${r.cost_microcredits === null && r.reserved_microcredits !== null ? `, up to ${usdText(r.reserved_microcredits)} reserved` : ""} · ` : ""}
        Usage: {r.units ?? "not reported"}
        {r.started_at ? ` · ordered ${formatTimeUtc(r.started_at)}` : ""}
      </div>
    </li>
  );
}
