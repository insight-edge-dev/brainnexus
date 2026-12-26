"use client";

/** The platform in figures (Mission 45): each says what it counts and opens the records it was counted from. */
import Link from "next/link";
import type { AgencyFigures as Figures } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { localText, workApi } from "../../lib/work-client";
import { SectionGate } from "../m41/common";
import "./map.css";

export function AgencyFigures({ mode }: { mode: ApiMode }) {
  const r = useSandbox<Figures>(mode, workApi.figures);
  usePoll(r.poll, 60_000, mode === "connected-sandbox");
  return (
    <section className="card" aria-labelledby="figures-h" data-testid="agency-figures">
      <div className="card-head">
        <h2 id="figures-h">The platform in figures</h2>
        {r.state.data ? <span className="small muted">All clients · read {localText(r.state.data.read_at)}</span> : null}
      </div>
      <div className="card-body">
        <SectionGate state={r.state} retry={r.retry} what="The figures" testId="figures-gate" rows={3}>
          {(d) => (
            <ul className="figure-list">
              {d.figures.map((f) => (
                <li key={f.key}>
                  <Link href={f.href} className="figure" data-testid="agency-figure" data-key={f.key} data-needs={f.needs_somebody && !r.lost}>
                    <span className="small">{f.label}</span>
                    <strong>{f.value === null ? "not counted yet" : f.value.toLocaleString("en")}</strong>
                    <span className="small muted">{f.meaning}</span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </SectionGate>
      </div>
    </section>
  );
}
