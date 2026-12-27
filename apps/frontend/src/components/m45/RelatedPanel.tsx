"use client";

/** Mission 45 (T08): which piece leads to which. The planner proposes, people decide; only a piece that is public gets a link. */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { RelatedView, Relation } from "../../contracts/generated";
import { contentHref } from "../../lib/content-client";
import type { ApiMode } from "../../lib/mode";
import { passportApi } from "../../lib/passport-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, RoleNote, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";

const KINDS: { key: Relation["kind"]; label: string }[] = [
  { key: "long_version", label: "The full video" },
  { key: "article", label: "The article" },
  { key: "post", label: "The post" },
  { key: "next_part", label: "The next part" },
  { key: "background", label: "Background" },
];

export function RelatedPanel({ mode, contentId, tenant }: { mode: ApiMode; contentId: string; tenant: string | null }) {
  const load = useCallback(() => passportApi.related(contentId, tenant), [contentId, tenant]);
  const s = useSandbox<RelatedView>(mode, load);
  const a = useAction();
  const id = useId();
  const [to, setTo] = useState("");
  const [kind, setKind] = useState<Relation["kind"]>("long_version");
  const [reason, setReason] = useState("");
  const act = (fn: () => Promise<unknown>, done: string) =>
    void a.run(async () => {
      await fn();
      s.refresh();
      return done;
    });
  return (
    <div className="card" data-testid="related">
      <div className="card-head">
        <h2>Related content</h2>
        <span className="small muted">Where this piece leads next, and what leads to it.</span>
      </div>
      <SectionGate state={s.state} retry={s.retry} what="Related content" testId="related-state">
        {(d) => (
          <div className="card-body stack">
            <p className="small" style={{ margin: 0 }} data-testid="related-link" data-linked={!!d.link.link}>
              <strong>Link in this piece:</strong> {d.link.label}
            </p>
            {d.relations.length ? (
              <ul className="stack" style={{ listStyle: "none", margin: 0, padding: 0, gap: "0.75rem" }} data-testid="related-list">
                {d.relations.map((r) => (
                  <li key={r.relation_id} data-testid="related-item" data-state={r.state} data-direction={r.direction}>
                    <div className="row" style={{ gap: "0.5rem", flexWrap: "wrap" }}>
                      <span className={`badge ${r.state === "accepted" ? "badge-ok" : "badge-warn"}`}>{r.state === "accepted" ? "In use" : r.source === "planner" ? "Proposed by the planner" : "Proposed"}</span>
                      <span className="small">
                        {r.direction === "to" ? r.kind_label : "Leads here"}: {r.piece.content_id.startsWith("nv-") ? r.piece.title : <Link href={contentHref(r.piece.content_id, tenant)}>{r.piece.title}</Link>} ({r.piece.format_label})
                      </span>
                      <span className="small muted">{r.piece.public ? "public" : "not public yet"}</span>
                    </div>
                    <p className="small muted" style={{ margin: "0.2rem 0" }}>{r.reason}</p>
                    {d.can_change ? (
                      <span className="btn-row">
                        {r.state === "proposed" ? (
                          <button type="button" className="btn btn-sm" disabled={a.busy} data-testid="related-accept" onClick={() => act(() => passportApi.decideRelated(contentId, r.relation_id, true), "Accepted.")}>
                            Use it
                          </button>
                        ) : null}
                        <button type="button" className="btn btn-sm" disabled={a.busy} data-testid="related-remove" onClick={() => act(() => passportApi.decideRelated(contentId, r.relation_id, false), "Removed. The planner does not propose it again.")}>
                          Remove
                        </button>
                      </span>
                    ) : null}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="small muted" style={{ margin: 0 }} data-testid="related-empty">
                No related piece yet.
              </p>
            )}
            {d.can_change ? (
              <>
                <div>
                  <button type="button" className="btn btn-sm" disabled={a.busy} data-testid="related-propose" onClick={() => act(() => passportApi.proposeRelated(contentId), "The planner compared this piece with the others of the brand.")}>
                    Let the planner propose
                  </button>
                </div>
                {d.choices.length ? (
                  <form
                    className="stack"
                    onSubmit={(e) => {
                      e.preventDefault();
                      act(() => passportApi.addRelated(contentId, { to_content: to, kind, reason: reason.trim() }), "Added.");
                    }}
                    data-testid="related-form"
                  >
                    <strong className="small">Add one yourself</strong>
                    <div className="toolbar">
                      <div className="field">
                        <label htmlFor={`${id}-to`}>This piece leads to</label>
                        <select id={`${id}-to`} className="select" value={to} onChange={(e) => setTo(e.target.value)} data-testid="related-to">
                          <option value="">Choose a piece</option>
                          {d.choices.map((c) => (
                            <option key={c.content_id} value={c.content_id}>
                              {c.title} ({c.format_label})
                            </option>
                          ))}
                        </select>
                      </div>
                      <div className="field">
                        <label htmlFor={`${id}-k`}>As</label>
                        <select id={`${id}-k`} className="select" value={kind} onChange={(e) => setKind(e.target.value as Relation["kind"])} data-testid="related-kind">
                          {KINDS.map((k) => (
                            <option key={k.key} value={k.key}>{k.label}</option>
                          ))}
                        </select>
                      </div>
                    </div>
                    <div className="field">
                      <label htmlFor={`${id}-r`}>Why they belong together</label>
                      <input id={`${id}-r`} className="input" value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} data-testid="related-reason" />
                    </div>
                    <div>
                      <button type="submit" className="btn" disabled={!to || reason.trim().length < 3 || a.busy} data-testid="related-add">
                        Add
                      </button>
                    </div>
                  </form>
                ) : null}
              </>
            ) : (
              <RoleNote reason={d.why_not} testId="related-why-not" />
            )}
            <ActionStatus a={a} testId="related-action" />
          </div>
        )}
      </SectionGate>
    </div>
  );
}
