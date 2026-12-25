"use client";

/**
 * Mission 44 (beyond RC4): what one step of a run received and what it left, from the stored record of the run. Used by
 * the live view and by the workflow editor. It shows what the backend gave this person and nothing else.
 */
import type { ExecutionGraphOut } from "../../contracts/generated";
import { contentMediaUrl } from "../../lib/content-client";
import { flowState } from "../../lib/flow-graph";
import { fileKind, stepFileName, viewingOrder } from "../../lib/run-files";

const count = (n: number) => `${n} file${n === 1 ? "" : "s"}`;

export function StepIO({ g, node, tenant, onSelect }: { g: ExecutionGraphOut; node: string; tenant: string | null; onSelect?: (id: string) => void }) {
  const from = g.edges.filter((e) => e.target === node).map((e) => e.source);
  const to = g.edges.filter((e) => e.source === node).map((e) => e.target);
  const step = (id: string) => {
    const n = g.nodes.find((x) => x.id === id);
    const label = n?.label ?? id;
    return onSelect ? (
      <button type="button" className="btn btn-sm btn-ghost" onClick={() => onSelect(id)}>
        {label}
      </button>
    ) : (
      <strong>{label}</strong>
    );
  };
  return (
    <dl className="kv" data-testid="step-io">
      <dt>Received from</dt>
      <dd>
        {from.length === 0 ? "nothing: the run starts here" : null}
        <ul className="plain">
          {from.map((id) => {
            const n = g.nodes.find((x) => x.id === id);
            const files = viewingOrder(g.files.filter((f) => f.node === id));
            const pictures = files.filter((f) => fileKind(f.mime_type) === "image" && f.in_content !== false && g.content_id).slice(0, 3);
            return (
              <li key={id} data-testid="step-input" data-from={id}>
                {step(id)} <span className="muted small">{[n ? flowState(n.state).label.toLowerCase() : null, files.length ? `${count(files.length)}: ${[...new Set(files.map(stepFileName))].slice(0, 4).join(", ")}` : null].filter(Boolean).join(" · ")}</span>
                {pictures.length ? (
                  <div className="row" style={{ gap: "0.3rem", margin: "0.3rem 0" }}>
                    {pictures.map((f) => (
                      // eslint-disable-next-line @next/next/no-img-element -- private bytes through the authenticated proxy
                      <img key={f.sha256} src={contentMediaUrl(g.content_id as string, f.sha256, "preview", tenant) ?? undefined} alt={stepFileName(f)} loading="lazy" height={54} style={{ borderRadius: 6 }} />
                    ))}
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>
      </dd>
      <dt>Passes on to</dt>
      <dd>
        {to.length > 0 ? null : g.nodes.find((x) => x.id === node)?.state === "failed" ? "nothing: the step failed" : "nothing: this is the last step"}
        {to.map((id) => (
          <span key={id}>{step(id)} </span>
        ))}
      </dd>
    </dl>
  );
}
