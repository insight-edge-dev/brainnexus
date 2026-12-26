"use client";

/**
 * Mission 44: one way from a brand to a finished piece. The topic and what is made are carried to the page that shows people and
 * cost and starts it; that page then opens the piece itself, where it is reviewed, approved and scheduled.
 */
import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";
import { createHref, DEFAULT_PIECE, PIECES } from "../../lib/create-content";
import type { WorkspaceScope } from "../m37/common";

export function CreateContent({ scope }: { scope: WorkspaceScope }) {
  const id = useId();
  const router = useRouter();
  const [topic, setTopic] = useState("");
  const [piece, setPiece] = useState(DEFAULT_PIECE);
  const roles = scope.roles ?? [];
  if (scope.admin || roles.includes("client_viewer") || !(roles.includes("brand_editor") || roles.includes("publisher"))) return null; // only an author starts a piece
  const brand = scope.brands.find((b) => b.brand_id === scope.brandId);
  const go = (e: FormEvent) => {
    e.preventDefault();
    router.push(createHref(piece, topic, scope.tenantParam, scope.brandId));
  };
  return (
    <section className="card mt-2" aria-label="Create content" data-testid="create-content">
      <div className="card-head">
        <div>
          <h2>Create content for {brand?.name ?? scope.brandId}</h2>
          <p>Next you see who presents and what it costs. Then you start it, review it, and it is approved and scheduled on its own page.</p>
        </div>
      </div>
      <form className="card-body stack" onSubmit={go}>
        <div className="form-grid">
          <div className="field">
            <label htmlFor={`${id}-t`}>Topic</label>
            <input id={`${id}-t`} className="input" required minLength={3} maxLength={200} value={topic} onChange={(e) => setTopic(e.target.value)} data-testid="create-topic" />
          </div>
          <div className="field">
            <label htmlFor={`${id}-f`}>What is made</label>
            <select id={`${id}-f`} className="select" value={piece} onChange={(e) => setPiece(e.target.value)} data-testid="create-format">
              {PIECES.map((p) => (
                <option key={p.v} value={p.v}>
                  {p.t}
                </option>
              ))}
            </select>
          </div>
        </div>
        <span className="btn-row">
          <button type="submit" className="btn btn-primary" disabled={topic.trim().length < 3} data-testid="create-continue">
            Continue
          </button>
        </span>
      </form>
    </section>
  );
}
