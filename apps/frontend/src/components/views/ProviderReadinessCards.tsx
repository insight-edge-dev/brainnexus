"use client";

/**
 * OpenAI and HeyGen readiness as the backend reports it (home lane E). Every check is computed from one field of
 * GET /sandbox/v1/providers; nothing is inferred from local configuration and no credential value is ever read.
 * "Ready" needs every check to pass. The human approvals that also gate real use (paid-execution authorization, a named
 * human GO) are governance facts, not API fields: they are listed as external and stay PENDING here.
 */
import { usdText } from "../../lib/executions-client";
import type { ProviderHealthItem, ProviderHealthList } from "../../lib/providers-client";
import { humanize } from "../../lib/format";
import { Icon } from "../ui/Icon";

export interface ReadinessCheck {
  id: string;
  label: string;
  pass: boolean;
  detail: string;
}

/** Pure: the checks for one provider id against the reported list (exported for tests and reuse). */
export function providerChecks(list: ProviderHealthList, providerId: string): { item: ProviderHealthItem | null; checks: ReadinessCheck[]; ready: boolean } {
  const item = list.items.find((p) => p.provider_id === providerId) ?? null;
  if (!item) {
    return {
      item: null,
      checks: [{ id: "registered", label: "Known to this installation", pass: false, detail: "not reported" }],
      ready: false,
    };
  }
  const ops = item.supported_operations ?? [];
  const checks: ReadinessCheck[] = [
    { id: "registered", label: "Known to this installation", pass: true, detail: `decision ${humanize(item.decision)}` },
    { id: "real-kind", label: "Real service (not simulated)", pass: item.kind === "real", detail: item.kind === "real" ? "real" : "simulated" },
    { id: "credential", label: "Key is set", pass: item.configured === true, detail: item.configured ? "set (never shown)" : "not set" },
    { id: "enabled", label: "Switched on", pass: item.enabled === true, detail: item.enabled ? "on" : "off" },
    { id: "operations", label: "What it can be asked for", pass: ops.length > 0, detail: ops.length ? ops.map((o) => humanize(o).toLowerCase()).join(", ") : "nothing" },
    {
      id: "cap",
      label: "Approved spending limit above zero",
      pass: typeof item.approved_cap_microcredits === "number" && item.approved_cap_microcredits > 0,
      detail: typeof item.approved_cap_microcredits === "number" ? usdText(item.approved_cap_microcredits) : "not reported",
    },
    { id: "real-execution", label: "Real orders are switched on for the installation", pass: list.real_execution === "ENABLED", detail: list.real_execution ? (list.real_execution === "ENABLED" ? "on" : "off") : "not reported" },
    { id: "circuit", label: "Not stopped after faults", pass: item.circuit_state === "CLOSED", detail: item.circuit_state ? (item.circuit_state === "CLOSED" ? "works" : "stopped for now") : "not reported" },
  ];
  return { item, checks, ready: checks.every((c) => c.pass) };
}

const TRACKED: { id: string; name: string; purpose: string }[] = [
  { id: "openai", name: "OpenAI", purpose: "text, structured output, reasoning, embeddings, images, speech" },
  { id: "heygen", name: "HeyGen", purpose: "presenter video (pilot)" },
];

function Card({ list, id, name, purpose }: { list: ProviderHealthList; id: string; name: string; purpose: string }) {
  const { item, checks, ready } = providerChecks(list, id);
  const blockers = checks.filter((c) => !c.pass);
  return (
    <section className="card" data-testid={`readiness-${id}`} data-ready={String(ready)} data-registered={String(!!item)}>
      <div className="card-head">
        <div>
          <h2>{name} readiness</h2>
          <p>{purpose} · as the server reports it</p>
        </div>
        <span className={`pill ${ready ? "ok" : "warn"}`} data-testid={`readiness-${id}-verdict`}>
          <Icon name={ready ? "check" : "lock"} size={13} /> {ready ? "Reported ready" : item ? `Not ready (${blockers.length} blocker${blockers.length === 1 ? "" : "s"})` : "Not registered"}
        </span>
      </div>
      <div className="card-body stack">
        <ul className="list">
          {checks.map((c) => (
            <li key={c.id} className="list-row" data-testid="readiness-check" data-check={c.id} data-pass={String(c.pass)}>
              <span className="svc-icon">
                <Icon name={c.pass ? "check" : "ban"} size={14} />
              </span>
              <div className="grow">
                <div className="list-title">{c.label}</div>
                <div className="list-sub">{c.detail}</div>
              </div>
              <span className={`badge ${c.pass ? "badge-ok" : "badge-warn"}`}>{c.pass ? "Pass" : "Blocked"}</span>
            </li>
          ))}
        </ul>
        <p className="small muted" style={{ margin: 0 }} data-testid={`readiness-${id}-external`}>
          Also required outside the API, still <strong>PENDING</strong>: paid-execution authorization and a named human GO. A reported
          credential is not permission to spend.
        </p>
      </div>
    </section>
  );
}

export function ProviderReadinessCards({ list }: { list: ProviderHealthList }) {
  return (
    <div className="grid grid-2" data-testid="provider-readiness-cards">
      {TRACKED.map((t) => (
        <Card key={t.id} list={list} {...t} />
      ))}
    </div>
  );
}
