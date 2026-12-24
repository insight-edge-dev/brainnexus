"use client";

/**
 * Version history of an automation: compare two versions (GET /automations/{id}/compare, Mission 43) and restore an
 * old one as a new draft (POST {id}/versions/{v}/restore). History is never rewritten: the approved version keeps running
 * and the restored draft needs its own validation and approval. Layout moves are not changes.
 */
import { useId, useState } from "react";
import { automationsApi, type AutomationDetail, type FieldChange, type VersionCompare } from "../../lib/multiclient-client";
import { formatUtc, shortId } from "../../lib/format";
import { NOT_REPORTED } from "../../lib/reported";
import { SandboxApiError } from "../../lib/sandbox-client";
import { StatusBadge } from "../ui/primitives";
import { ApiUnavailable } from "../ui/resource";
import { ActionError, ActionStatus, RoleNote, useAction } from "../m37/common";

function show(v: unknown): string {
  if (v === undefined) return "unset";
  if (v === null) return "null";
  return typeof v === "string" ? v : JSON.stringify(v);
}

const change = (c: FieldChange) => `${c.field}: ${show(c.from)} → ${show(c.to)}`;

export function DiffView({ diff, testId = "ver-diff" }: { diff: VersionCompare; testId?: string }) {
  if (diff.identical)
    return (
      <p className="small muted" data-testid={`${testId}-none`}>
        No differences in nodes, connections or settings{diff.layout_changed.length ? ` (${diff.layout_changed.length} nodes moved, which changes nothing a run does)` : ""}.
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
      {sec("Nodes added", diff.nodes.added.map((n) => `${n.id} (${n.type})`), "nodes-added", "ok")}
      {sec("Nodes removed", diff.nodes.removed.map((n) => `${n.id} (${n.type})`), "nodes-removed", "bad")}
      {sec("Nodes changed", diff.nodes.changed.flatMap((n) => n.changes.map((c) => `${n.id}: ${change(c)}`)), "nodes-changed", "warn")}
      {sec("Connections added", diff.edges.added.map((e) => `${e.from} → ${e.to}`), "edges-added", "ok")}
      {sec("Connections removed", diff.edges.removed.map((e) => `${e.from} → ${e.to}`), "edges-removed", "bad")}
      {diff.settings.length ? (
        <div data-testid={`${testId}-settings`}>
          <strong className="small">Settings changed</strong>
          <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>
            {diff.settings.map((c) => (
              <li key={c.field} data-key={c.field}>
                <code>{c.field}</code>: {show(c.from)} → {show(c.to)}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}

export function VersionHistoryDiff({ tp, a, blocked, onRestored, dirty = false }: { tp: string | null; a: AutomationDetail; blocked: string | null; onRestored: () => void; /** Unsaved edits: a restore would drop them. */ dirty?: boolean }) {
  const act = useAction();
  const id = useId();
  const versions = a.versions ?? [];
  const nums = versions.map((v) => v.version);
  const [from, setFrom] = useState<number | null>(nums[1] ?? null);
  const [to, setTo] = useState<number | null>(nums[0] ?? null);
  const [state, setState] = useState<{ status: "idle" | "loading" | "ok" | "unavailable" | "error"; diff?: VersionCompare; error?: unknown; label?: string }>({ status: "idle" });
  const compare = async () => {
    if (from === null || to === null || from === to) return;
    setState({ status: "loading" });
    try {
      setState({ status: "ok", diff: await automationsApi.compare(tp, a.automation_id, from, to), label: `v${from} → v${to}` });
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
              {v.version !== a.latest_version && a.status !== "archived" ? (
                <button
                  type="button"
                  className="btn btn-sm"
                  data-testid="ver-restore"
                  disabled={!!blocked || act.busy || dirty}
                  title={dirty ? "Save or leave your changes first." : `Copy v${v.version} into a new draft. The history stays.`}
                  onClick={() =>
                    void act.run(async () => {
                      const r = await automationsApi.restoreVersion(tp, a.automation_id, v.version, a.latest_version);
                      onRestored();
                      return `v${v.version} is now draft v${r.latest_version}. It needs validation and an independent approval.`;
                    })
                  }
                >
                  Restore as a draft
                </button>
              ) : null}
            </li>
          ))}
        </ol>
      )}
      {versions.length >= 2 ? (
        <div className="card-body stack">
          <RoleNote reason={blocked} testId="ver-restore-note" />
          <ActionStatus a={act} testId="ver-restore" />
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
            <ApiUnavailable what="Comparing versions" reason="The backend has no compare route in this build" contract="GET /sandbox/v1/automations/{automation_id}/compare" testId="ver-diff-unavailable" />
          ) : null}
          {state.status === "error" ? <ActionError error={state.error} testId="ver-diff-error" /> : null}
        </div>
      ) : null}
    </section>
  );
}
