"use client";

/**
 * Mission 44 (beyond RC4): what a test run of the editor is doing right now. A test is accepted at once (QUEUED) and works
 * in the background, so the editor stays usable and this line follows it from the stored state until it ends.
 */
import Link from "next/link";
import { useCallback } from "react";
import type { ApiMode } from "../../lib/mode";
import type { ExecutionGraphOut } from "../../contracts/generated";
import { executionHref, executionsApi } from "../../lib/executions-client";
import { flowState } from "../../lib/flow-graph";
import { automationHref } from "../../lib/multiclient-client";
import { usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError } from "../m37/common";

export type StartedTest = { kind: "production" | "automation"; id: string; automationId: string; what: string };

export function TestProgress({ mode, test, tenant }: { mode: ApiMode; test: StartedTest; tenant: string | null }) {
  const load = useCallback(() => executionsApi.graph(tenant, test.kind, test.id, "workflow"), [test, tenant]);
  const run = useSandbox<ExecutionGraphOut>(mode, load);
  const s = run.state.data;
  usePoll(run.poll, 2500, !s || s.moving);
  const of = s?.nodes.filter((n) => n.state !== "skipped").length ?? 0;
  const done = s?.nodes.filter((n) => n.state === "completed").length ?? 0;
  const now = s?.nodes.filter((n) => n.state === "running" || n.state === "retrying").map((n) => n.label) ?? [];
  return (
    <div className="card card-pad row" style={{ flexWrap: "wrap", gap: "0.8rem" }} data-testid="editor-test-run" data-state={s?.state ?? "loading"}>
      <div className="stack grow" style={{ gap: "0.3rem", minWidth: "min(260px, 100%)" }}>
        <div role="status">
          {!s || s.moving ? <span className="spinner" aria-hidden="true" /> : null} <strong>{test.what}</strong>: {s ? flowState(s.state).label.toLowerCase() : "reading its state…"}
          {now.length ? `, now at ${now.map((x) => `“${x}”`).join(" and ")}` : ""}
          {of ? ` · ${done} of ${of} steps done` : ""}
        </div>
        {of ? <progress max={of} value={done} aria-label="Steps done" style={{ width: "100%" }} /> : null}
        <span className="small muted">Simulated providers: nothing is paid, scheduled, approved or published. You can keep editing.</span>
        {run.state.error && !s ? <ActionError error={run.state.error} testId="editor-test-error" /> : null}
      </div>
      <Link className="btn btn-primary" href={executionHref(test.kind, test.id, tenant)} data-testid="editor-test-watch">
        {s && !s.moving ? "See every step" : "Watch it live"}
      </Link>
      {test.kind === "automation" ? (
        <Link className="btn" href={automationHref(test.automationId, tenant, null, `/runs/${encodeURIComponent(test.id)}`)}>
          Open the test run
        </Link>
      ) : null}
    </div>
  );
}
