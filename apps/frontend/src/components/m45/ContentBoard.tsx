"use client";

/**
 * Mission 45: every piece at its step, from the idea (an open content request) to what was learned. The step comes from
 * the one lifecycle of the backend (core/content_lifecycle.py); a piece that stopped stays at the step where it stopped
 * and says why. Counts are complete, the cards are the newest of each step.
 */
import Link from "next/link";
import type { ContentBoard as Board, ContentItemSummary } from "../../contracts/generated";
import { contentHref } from "../../lib/content-client";
import type { ContentStep } from "../../lib/content-view";
import { relativeTime } from "../../lib/format";
import { MediaBadge } from "../m44/MediaBadge";
import { Thumb } from "../m43/ContentItems";
import { EmptyState } from "../ui/primitives";
import "./content-board.css";

/** The first column joins what people asked for and what has not begun yet. */
const IDEA = "requested";
const NAME: Partial<Record<ContentStep, string>> = {
  requested: "Idea", researching: "Research", planning: "Plan", generating: "Creation", rendering: "Picture and film", quality_review: "Quality check", awaiting_approval: "Approval",
  performance: "Results",
};
export const stepName = (phase: string, label: string): string => NAME[phase as ContentStep] ?? label;

function Card({ it, admin, onQuick }: { it: ContentItemSummary; admin: boolean; onQuick: (it: ContentItemSummary) => void }) {
  const tenant = admin ? it.tenant_id : null;
  return (
    <li className="step-card" data-testid="step-card" data-content-id={it.content_id}>
      <button type="button" className="media-thumb" onClick={() => onQuick(it)} aria-label={`${it.media_kind === "video" ? "Play" : "Look at"} ${it.title}`} data-testid="content-quick">
        <Thumb it={it} tenant={tenant} />
      </button>
      <div>
        <Link href={contentHref(it.content_id, tenant)} className="cell-title">{it.title}</Link>
        <span className="small muted">
          {admin ? `${it.client_name ?? it.tenant_id} · ` : ""}{it.brand_name ?? it.brand_id ?? "brand not reported"} · {it.format_label ?? "type not reported"}
        </span>
        <span>
          {it.stopped_label ? <span className="badge badge-warn" data-testid="step-card-stopped">{it.stopped_label}</span> : null} <MediaBadge of={it} />
        </span>
        <span className="small">{it.next_step ?? it.required_action ?? it.reason_text ?? it.status_reason}</span>
        <span className="small muted">{relativeTime(it.updated_at)}</span>
      </div>
    </li>
  );
}

export function ContentBoard({ d, admin, step, onStep, onQuick, onAll, filtered, onReset }: {
  d: Board; admin: boolean; step: ContentStep | ""; onStep: (s: ContentStep | "") => void; onQuick: (it: ContentItemSummary) => void; onAll: (s: ContentStep) => void; filtered: boolean; onReset: () => void;
}) {
  const count = (phase: string, n: number) => (phase === IDEA ? n + d.ideas_count : n);
  const shown = d.columns.filter((c) => (step ? c.phase === step : count(c.phase, c.count) > 0));
  return (
    <div data-testid="content-steps">
      <ol className="steps-rail" aria-label="Steps of a piece">
        {d.columns.map((c) => {
          const n = count(c.phase, c.count);
          return (
            <li key={c.phase}>
              <button type="button" aria-pressed={step === c.phase} data-empty={n === 0} onClick={() => onStep(step === c.phase ? "" : c.phase)} data-testid={`step-${c.phase}`}>
                <strong>{n}</strong>
                <span>{stepName(c.phase, c.label)}</span>
              </button>
            </li>
          );
        })}
      </ol>
      {shown.length === 0 ? (
        <EmptyState title={filtered ? "Nothing matches these filters" : "No content yet"} testId="content-empty">
          {filtered ? <button type="button" className="btn btn-sm" onClick={onReset}>Clear filters</button> : <>Ask for a piece under <Link href="/content/requests">Requests</Link>, or start one in Automations.</>}
        </EmptyState>
      ) : null}
      {shown.map((c) => {
        const ideas = c.phase === IDEA ? d.ideas : [];
        const n = count(c.phase, c.count);
        return (
          <section key={c.phase} className="step-block" aria-labelledby={`step-h-${c.phase}`} data-testid={`step-block-${c.phase}`}>
            <header>
              <h3 id={`step-h-${c.phase}`}>{stepName(c.phase, c.label)} <span className="tab-count">{n}</span></h3>
              <span className="btn-row">
                {c.phase === IDEA && d.ideas_count > 0 ? <Link className="btn btn-sm" href="/content/requests">Open the requests</Link> : null}
                {c.count > c.items.length ? <button type="button" className="btn btn-sm" onClick={() => onAll(c.phase)} data-testid="step-all">Show all {c.count}</button> : null}
              </span>
            </header>
            {n === 0 ? <p className="small muted" style={{ margin: 0 }}>No piece is at this step.</p> : (
              <ul className="step-cards">
                {ideas.map((r) => (
                  <li key={r.request_id} className="step-card is-idea" data-testid="step-idea">
                    <div>
                      <strong>{r.topic}</strong>
                      <span className="small muted">
                        {admin ? `${r.client_name ?? r.tenant_id} · ` : ""}{r.brand_name ?? r.brand_id} · {r.format_label}
                      </span>
                      <span className="small">Asked for by {r.requested_by}{r.wanted_by ? `, wanted by ${r.wanted_by}` : ""}. Nobody has started it yet.</span>
                      <span className="small muted">{relativeTime(r.created_at)}</span>
                    </div>
                  </li>
                ))}
                {c.items.map((it) => <Card key={it.content_id} it={it} admin={admin} onQuick={onQuick} />)}
              </ul>
            )}
          </section>
        );
      })}
    </div>
  );
}
