"use client";

/**
 * Mission 45: says on the dashboards whether new pieces of this client are simulated or can be real, read from the client's
 * stored approvals. One piece can be real only after a person confirmed its highest cost.
 */
import Link from "next/link";
import { useCallback } from "react";
import type { ClientSpendingOut } from "../../contracts/generated";
import { modeOf, spendingApi } from "../../lib/spending-client";
import { useSandbox } from "../../lib/use-sandbox";

export function ContentMode({ tenant }: { tenant: string | null }) {
  const load = useCallback(() => spendingApi.get(tenant), [tenant]);
  const { state } = useSandbox<ClientSpendingOut>("connected-sandbox", load);
  if (state.status === "loading" || state.status === "idle") return null;
  if (state.error?.status === 403) return null; // this account does not see the spending approvals; each piece carries its own badge
  const m = state.data ? modeOf(state.data) : null;
  return (
    <p className="small row" style={{ margin: 0, gap: "0.5rem", flexWrap: "wrap" }} data-testid="content-mode" data-real={m ? String(m.real) : "unknown"}>
      {m ? <span className={`badge ${m.real ? "badge-info" : "badge-hold"}`}>{m.label}</span> : null}
      <span className="muted">{m ? m.text : "It could not be read whether real content is possible. Each piece says whether it is real or simulated."}</span>
      {m ? <Link href="/spending">Spending approvals</Link> : null}
    </p>
  );
}
