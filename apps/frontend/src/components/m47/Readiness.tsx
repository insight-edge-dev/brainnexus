"use client";

/** What is there and what is missing before a person decides about a release. The report prepares; it decides nothing. */
import { useCallback } from "react";
import type { ReleaseReadinessOut } from "../../contracts/generated";
import { aiGovernanceApi } from "../../lib/ai-governance-client";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";

const GATE = { T19: "For the check on the test server", T47: "For the independent check" } as const;
const STATE = { there: ["ok", "There"], missing: ["warn", "Missing"], problem: ["bad", "Problem"] } as const;

export function Readiness({ mode, release }: { mode: ApiMode; release: string }) {
  const load = useCallback(() => aiGovernanceApi.readiness(release), [release]);
  const s = useSandbox<ReleaseReadinessOut>(mode, load);
  const a = useAction();
  return (
    <SectionGate state={s.state} retry={s.retry} what="The report" testId="readiness-state" rows={1}>
      {(d) => (
        <div className="stack small" data-testid="readiness">
          <p style={{ margin: 0 }}>{d.note}</p>
          {d.reports.map((r) => (
            <div key={r.report_id} data-testid={`readiness-${r.gate}`} data-complete={r.complete}>
              <strong>{GATE[r.gate]}, {r.for_person}</strong>, {formatUtc(r.created_at)}. {r.for_this_build ? "" : "For another build: make a new one. "}{r.complete ? "Nothing is missing. This is no decision." : `${r.missing.length} missing.`}
              <ul style={{ margin: "4px 0 0", paddingLeft: "1.1rem" }}>{r.items.map((i) => <li key={i.id} style={{ overflowWrap: "anywhere" }}><span className={`badge badge-${STATE[i.state][0]}`}>{STATE[i.state][1]}</span> {i.title}: {i.text}</li>)}</ul>
            </div>
          ))}
          <span className="btn-row"><button type="button" className="btn btn-sm" disabled={a.busy} data-testid="readiness-now" onClick={() => void a.run(async () => { await aiGovernanceApi.prepare(release); s.refresh(); return "The report is new."; })}>{a.busy ? "Collecting…" : "Collect it now"}</button></span>
          <ActionStatus a={a} testId="readiness" />
        </div>
      )}
    </SectionGate>
  );
}
