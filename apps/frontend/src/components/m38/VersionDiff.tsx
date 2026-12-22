"use client";

/**
 * Mission 38 (PROPOSED beyond RC4; sandbox, pre-T00): version history with a diff between two versions.
 * The latest definition comes with GET /automations/{id}; any other version is read from
 * GET /automations/{id}/versions/{v} (an ASSUMED route, not in lane A's list: when the backend does not have it the
 * panel says so and compares nothing). Positions are layout only and never count as a change.
 */
import { useId, useState } from "react";
import { diffDefinitions, diffIsEmpty, type DefinitionDiff } from "../../lib/automation-graph";
import { automationsApi, type AutomationDetail, type Definition } from "../../lib/multiclient-client";
import { formatUtc, shortId } from "../../lib/format";
import { NOT_REPORTED } from "../../lib/reported";
import { SandboxApiError } from "../../lib/sandbox-client";
import { StatusBadge } from "../ui/primitives";
import { ApiUnavailable } from "../ui/resource";
import { ActionError } from "../m37/common";

function show(v: unknown): string {
  if (v === undefined) return "unset";
  if (v === null) return "null";
  return typeof v === "string" ? v : JSON.stringify(v);
}

export function DiffView({ diff, testId = "ver-diff" }: { diff: DefinitionDiff; testId?: string }) {
  if (diffIsEmpty(diff))
    return (
      <p className="small muted" data-testid={`${testId}-none`}>
        No differences in nodes, connections or settings (layout moves are not changes).
      </p>
    );
  const sec = (title: string, items: string[], key: string, tone: "ok" | "bad" | "warn") =>
    items.length ? (
      <div data-testid={`${testId}-${key}`}>
        <strong className="small">{title}</strong>
        <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>
          {items.map((x) => (
            <li key={x}>
              <span className={`badge badge-${tone}`}>{tone === "ok" ? "+" : tone === "bad" ? "−" : "~"}</span> <code>{x}</code>
            </li>
          ))}
        </ul>
      </div>
    ) : null;
  return (
    <div className="stack" data-testid={testId}>
      {sec("Nodes added", diff.nodesAdded, "nodes-added", "ok")}
      {sec("Nodes removed", diff.nodesRemoved, "nodes-removed", "bad")}
      {sec("Nodes changed", diff.nodesChanged.map((n) => `${n.id}: ${n.keys.join(", ")}`), "nodes-changed", "warn")}
      {sec("Connections added", diff.edgesAdded, "edges-added", "ok")}
      {sec("Connections removed", diff.edgesRemoved, "edges-removed", "bad")}
      {diff.settingsChanged.length ? (
        <div data-testid={`${testId}-settings`}>
          <strong className="small">Settings changed</strong>
          <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>
            {diff.settingsChanged.map((c) => (
              <li key={c.key} data-key={c.key}>
                <code>{c.key}</code>: {show(c.from)} → {show(c.to)}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}

export function VersionHistoryDiff({ tp, a }: { tp: string | null; a: AutomationDetail }) {
  const id = useId();
  const versions = a.versions ?? [];
  const nums = versions.map((v) => v.version);
  const [from, setFrom] = useState<number | null>(nums[1] ?? null);
  const [to, setTo] = useState<number | null>(nums[0] ?? null);
  const [state, setState] = useState<{ status: "idle" | "loading" | "ok" | "unavailable" | "error"; diff?: DefinitionDiff; error?: unknown; label?: string }>({ status: "idle" });
  const definitionOf = async (v: number): Promise<Definition> => {
    if (v === a.latest_version && a.latest_definition) return a.latest_definition;
    const r = await automationsApi.version(tp, a.automation_id, v);
    if (!r.definition) throw new SandboxApiError(`Version v${v} came back without its definition.`, 200, "DEFINITION_NOT_REPORTED", null, false);
    return r.definition;
  };
  const compare = async () => {
    if (from === null || to === null || from === to) return;
    setState({ status: "loading" });
    try {
      const [da, db] = await Promise.all([definitionOf(from), definitionOf(to)]);
      setState({ status: "ok", diff: diffDefinitions(da, db), label: `v${from} → v${to}` });
    } catch (e) {
      if (e instanceof SandboxApiError && (e.status === 404 || e.status === 405)) setState({ status: "unavailable" });
      else setState({ status: "error", error: e });
    }
  };
  return (
    <section className="card mt-2" aria-labelledby={`${id}-h`} data-testid="ver-history">
      <div className="card-head">
        <h2 id={`${id}-h`}>Version history</h2>
      </div>
      {versions.length === 0 ? (
        <p className="card-body muted">No versions reported.</p>
      ) : (
        <ol className="list" data-testid="ver-history-list">
          {versions.map((v) => (
            <li key={v.version} className="list-row" data-testid="ver-history-row" data-version={v.version}>
              <div className="grow">
                <div className="list-title">
                  v{v.version} <StatusBadge value={v.state} />
                </div>
                <div className="list-sub">
                  by {v.created_by ?? NOT_REPORTED}
                  {v.created_at ? ` · ${formatUtc(v.created_at)}` : ""}
                  {v.approved_by ? ` · approved by ${v.approved_by}${v.approved_at ? ` ${formatUtc(v.approved_at)}` : ""}` : ""} · <code>{shortId(v.definition_sha256, 12)}</code>
                </div>
              </div>
            </li>
          ))}
        </ol>
      )}
      {versions.length >= 2 ? (
        <div className="card-body stack">
          <form
            className="row"
            style={{ gap: "0.75rem", flexWrap: "wrap", alignItems: "end" }}
            onSubmit={(e) => {
              e.preventDefault();
              void compare();
            }}
          >
            <div className="field">
              <label htmlFor={`${id}-f`}>From</label>
              <select id={`${id}-f`} className="select" data-testid="ver-diff-from" value={from ?? ""} onChange={(e) => setFrom(Number(e.target.value))}>
                {nums.map((n) => (
                  <option key={n} value={n}>
                    v{n}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor={`${id}-t`}>To</label>
              <select id={`${id}-t`} className="select" data-testid="ver-diff-to" value={to ?? ""} onChange={(e) => setTo(Number(e.target.value))}>
                {nums.map((n) => (
                  <option key={n} value={n}>
                    v{n}
                  </option>
                ))}
              </select>
            </div>
            <button type="submit" className="btn" data-testid="ver-diff-compare" disabled={from === to || state.status === "loading"}>
              {state.status === "loading" ? "Comparing…" : "Compare versions"}
            </button>
            {from === to ? <span className="small muted">Choose two different versions.</span> : null}
          </form>
          {state.status === "ok" && state.diff ? (
            <div>
              <p className="small">
                <strong>Changes {state.label}</strong>
              </p>
              <DiffView diff={state.diff} />
            </div>
          ) : null}
          {state.status === "unavailable" ? (
            <ApiUnavailable what="Reading an older version" reason="The backend has no per-version read route in this build" contract="GET /sandbox/v1/automations/{automation_id}/versions/{version}" testId="ver-diff-unavailable" />
          ) : null}
          {state.status === "error" ? <ActionError error={state.error} testId="ver-diff-error" /> : null}
        </div>
      ) : null}
    </section>
  );
}
