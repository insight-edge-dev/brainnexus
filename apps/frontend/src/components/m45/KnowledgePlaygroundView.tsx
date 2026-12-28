"use client";

/**
 * /intelligence/playground (Mission 45): ask what is known. The answer comes from the same search every agent uses, and
 * the brief from the same step production uses, without an AI service and without cost.
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { LibraryEntries, PlaygroundAnswer, PlaygroundAsk, PlaygroundBrief, PlaygroundHit, PlaygroundTries } from "../../contracts/generated";
import { ldKey } from "../../lib/category-intel";
import { formatUtc } from "../../lib/format";
import { libraryApi, playgroundApi } from "../../lib/library-client";
import type { ApiMode } from "../../lib/mode";
import { dateText } from "../../lib/studio-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { SyntheticLabel } from "../SyntheticLabel";
import { EmptyState, Notice } from "../ui/primitives";
import { BrandAccess, KnowledgePage, type KnowledgePlace } from "./knowledge-place";

const FOR: [NonNullable<PlaygroundAsk["brief_for"]>, string][] = [
  ["whatsapp", "WhatsApp"],
  ["instagram", "Instagram"],
  ["youtube", "YouTube"],
  ["facebook", "Facebook"],
  ["linkedin", "LinkedIn"],
  ["x", "X"],
];
const AGES = [
  ["", "Any age"],
  ["30", "Not older than a month"],
  ["90", "Not older than 3 months"],
  ["365", "Not older than a year"],
] as const;
const LEFT: Record<string, string> = {
  ai_use: "that AI may not read, or for which nobody said that it may",
  agent: "meant for other agents",
  trust: "trusted less than you asked for",
  age: "too old for your question",
  category: "of another subject area",
  duplicate: "with the same text as another one",
  unrelated: "that have nothing to do with the question",
  budget: "left out because the answer was long enough",
};

export function KnowledgePlaygroundView({ mode }: { mode: ApiMode }) {
  return (
    <KnowledgePage mode={mode} area="client" testId="playground" title="Ask the knowledge" subtitle="See what the agents would find for a question, from which source and how sure it is. Nothing is ordered, nothing is published and nothing costs anything here.">
      {(place) =>
        place.brandId && place.owner ? (
          <Playground key={`${place.key}|${place.brandId}`} mode={mode} place={place} tenant={place.owner} brand={place.brandId} />
        ) : (
          <EmptyState icon="brand" title="Choose a brand." testId="playground-no-brand">
            A question is always asked for one brand, because each brand may know different things.
          </EmptyState>
        )
      }
    </KnowledgePage>
  );
}

function Playground({ mode, place, tenant, brand }: { mode: ApiMode; place: KnowledgePlace; tenant: string; brand: string }) {
  const id = useId();
  const [question, setQuestion] = useState("");
  const [node, setNode] = useState("");
  const [agent, setAgent] = useState("");
  const [trust, setTrust] = useState("");
  const [age, setAge] = useState("");
  const [brief, setBrief] = useState("");
  const [instruction, setInstruction] = useState("");
  const [answer, setAnswer] = useState<PlaygroundAnswer | null>(null);
  const load = useCallback(() => playgroundApi.tries(tenant, brand), [tenant, brand]);
  const tries = useSandbox<PlaygroundTries>(mode, load);
  const loadMay = useCallback(() => libraryApi(place.owner).list({ limit: 1 }), [place.owner]);
  const may = useSandbox<LibraryEntries>(mode, loadMay);
  const a = useAction();
  const ask = () =>
    a.run(async () => {
      setAnswer(
        await playgroundApi.ask(
          {
            tenant_id: tenant,
            brand_id: brand,
            question: question.trim(),
            node_id: node || null,
            agent_role: agent || null,
            min_trust: (trust || null) as PlaygroundAsk["min_trust"],
            max_age_days: age ? Number(age) : null,
            brief_for: (brief || null) as PlaygroundAsk["brief_for"],
            instruction: brief && instruction.trim() ? instruction.trim() : null,
          },
          ldKey("ask"),
        ),
      );
      tries.refresh();
    });
  return (
    <div className="stack section">
      {may.state.data ? <BrandAccess place={place} d={may.state.data} brandId={brand} onChanged={may.refresh} /> : null}
      <form
        className="card"
        onSubmit={(e) => {
          e.preventDefault();
          if (!a.busy && question.trim().length > 1) ask();
        }}
        data-testid="playground-form"
      >
        <div className="card-body stack">
          <div className="field">
            <label htmlFor={`${id}-q`}>Your question or the subject of a piece</label>
            <textarea id={`${id}-q`} className="textarea" style={{ minHeight: 70 }} value={question} maxLength={2000} onChange={(e) => setQuestion(e.target.value)} data-testid="playground-question" />
          </div>
          <div className="form-grid">
            <Choice label="Subject area" value={node} onChange={setNode} options={[["", "Everything this brand may use"], ...place.nodes.map((n) => [n.node_id, n.path_label] as const)]} testId="playground-node" />
            <Choice label="As which agent" value={agent} onChange={setAgent} options={[["", "Any agent"], ...place.agents.map((x) => [x.role_id, x.name] as const)]} testId="playground-agent" />
            <Choice
              label="Trusted at least"
              value={trust}
              onChange={setTrust}
              options={[
                ["", "Any trust"],
                ["normal", "Normal"],
                ["high", "High"],
              ]}
              testId="playground-trust"
            />
            <Choice label="Age" value={age} onChange={setAge} options={AGES} testId="playground-age" />
            <Choice label="Also write a content brief" value={brief} onChange={setBrief} options={[["", "No, only show what is known"], ...FOR.map(([k, l]) => [k, `Yes, for ${l}`] as const)]} testId="playground-brief-for" />
          </div>
          {brief ? (
            <div className="field">
              <label htmlFor={`${id}-i`}>Try one more instruction (optional)</label>
              <textarea id={`${id}-i`} className="textarea" style={{ minHeight: 70 }} placeholder="Write for beginners in a friendly tone." value={instruction} maxLength={4000} onChange={(e) => setInstruction(e.target.value)} data-testid="playground-instruction" />
              <span className="field-hint">The brief is then made twice: as the brand is set up now, and with your instruction. The settings of the brand are not changed.</span>
            </div>
          ) : null}
          <div className="btn-row">
            <button type="submit" className="btn btn-primary" disabled={a.busy || question.trim().length < 2} data-testid="playground-ask">
              {a.busy ? "Looking…" : "Ask"}
            </button>
          </div>
          <ActionStatus a={a} testId="playground-action" />
        </div>
      </form>
      {answer ? <Answer a={answer} /> : null}
      <section className="card" aria-labelledby={`${id}-t`}>
        <div className="card-head">
          <div>
            <h2 id={`${id}-t`}>Asked before</h2>
            <p className="small muted">Questions about this brand and what was found then. The text of the entries is not kept here.</p>
          </div>
        </div>
        <SectionGate state={tries.state} retry={tries.retry} what="earlier questions" testId="playground-tries-state">
          {(d) =>
            d.tries.length === 0 ? (
              <div className="card-body">
                <EmptyState icon="search" title="Nobody has asked anything yet." testId="playground-tries-empty" />
              </div>
            ) : (
              <ul className="list" data-testid="playground-tries">
                {d.tries.map((t) => (
                  <li key={t.try_id} className="list-row" data-testid="playground-try">
                    <div className="grow">
                      <div className="list-title">{t.question}</div>
                      <div className="small muted">
                        {t.hits.length === 0 ? "Nothing found" : `Found: ${t.hits.slice(0, 3).map((h) => `${h.title ?? "without a title"}${h.version ? ` (version ${h.version})` : ""}`).join(", ")}${t.hits.length > 3 ? ` and ${t.hits.length - 3} more` : ""}`} · {t.created_by}, {formatUtc(t.created_at)}
                      </div>
                    </div>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => {
                        setQuestion(t.question);
                        window.scrollTo({ top: 0, behavior: "smooth" });
                      }}
                    >
                      Ask again
                    </button>
                  </li>
                ))}
              </ul>
            )
          }
        </SectionGate>
      </section>
    </div>
  );
}

function Choice({ label, value, options, onChange, testId }: { label: string; value: string; options: readonly (readonly [string, string])[]; onChange: (v: string) => void; testId: string }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select id={id} className="select" value={value} onChange={(e) => onChange(e.target.value)} data-testid={testId}>
        {options.map(([v, l]) => (
          <option key={v} value={v}>
            {l}
          </option>
        ))}
      </select>
    </div>
  );
}

const SURE: Record<PlaygroundAnswer["uncertainty"], [string, "ok" | "warn" | "bad"]> = {
  supported: ["There is approved knowledge about this. A piece may state it.", "ok"],
  context_only: ["What answers this best is not approved yet. Agents may read it; a piece must not state it as a fact.", "warn"],
  nothing_found: ["Nothing is known about this. An agent would have to stop instead of making something up.", "bad"],
};

function Answer({ a }: { a: PlaygroundAnswer }) {
  const [said, tone] = SURE[a.uncertainty];
  const left = Object.entries(a.left_out).filter(([, n]) => n > 0);
  return (
    <section className="stack" data-testid="playground-answer" data-sure={a.uncertainty} aria-live="polite">
      <Notice tone={tone}>{said}</Notice>
      <p className="small muted" data-testid="playground-search">
        {a.search.mode === "meaning" ? "Searched by words and by meaning." : `Searched by words only: an entry that says the same in other words may be missed.${a.search.reason ? ` ${a.search.reason}` : ""}`}
        {left.length ? ` Not shown: ${left.map(([k, n]) => `${n} ${LEFT[k] ?? k}`).join("; ")}.` : ""}
        {a.screened ? ` ${a.screened} held back because the text reads like an instruction to an AI.` : ""}
      </p>
      {a.items.map((h, i) => (
        <Hit key={h.item_ref} h={h} n={i + 1} />
      ))}
      {a.brief ? (
        <div className={a.with_instruction ? "grid grid-2" : "stack"} data-testid="playground-briefs">
          <Brief b={a.brief} title={a.with_instruction ? "Brief as the brand is set up now" : "Content brief"} testId="playground-brief" />
          {a.with_instruction ? <Brief b={a.with_instruction} title="Brief with your instruction" testId="playground-brief-2" /> : null}
        </div>
      ) : null}
    </section>
  );
}

function Hit({ h, n }: { h: PlaygroundHit; n: number }) {
  const source = h.provenance.source_label ?? "source not reported";
  return (
    <article className="card" data-testid="playground-hit" data-usage={h.usage}>
      <div className="card-head">
        <div>
          <h3 style={{ margin: 0, fontSize: "1rem" }}>
            {n}. {h.title ?? source} {h.synthetic ? <SyntheticLabel /> : null}
          </h3>
          <p className="small muted">
            {h.entry_id && h.level !== "shared" ? <Link href={`/intelligence/library?entry=${h.entry_id}`}>{source}</Link> : source}
            {h.version ? ` · version ${h.version}` : ""}
            {h.age_days === null || h.age_days === undefined ? "" : h.age_days === 0 ? " · from today" : ` · ${h.age_days} ${h.age_days === 1 ? "day" : "days"} old`}
            {h.valid_until ? ` · valid until ${dateText(h.valid_until)}` : ""}
          </p>
        </div>
        <span className={`pill ${h.usage === "claim_support" ? "ok" : "warn"}`}>{h.usage === "claim_support" ? "May support a statement" : "Context only"}</span>
      </div>
      <div className="card-body stack" style={{ gap: "0.5rem" }}>
        <p style={{ margin: 0, whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{h.content}</p>
        <p className="small muted" style={{ margin: 0 }} data-testid="playground-why">
          Why it was found: {h.why}
        </p>
      </div>
    </article>
  );
}

function Brief({ b, title, testId }: { b: PlaygroundBrief; title: string; testId: string }) {
  const rows: [string, string[]][] = [
    ["Said", [b.manner + (b.audience ? `, for ${b.audience}` : "")]],
    ["Followed", b.followed],
    ["Words", b.instead],
    ["Never says", b.avoid],
    ["Still open", b.remarks],
  ];
  return (
    <section className="card" data-testid={testId}>
      <div className="card-head">
        <div>
          <h2>{title}</h2>
          <p className="small muted">Made by the fixed rules production starts with. No AI wrote this.</p>
        </div>
      </div>
      <div className="card-body stack">
        {b.enough ? null : <Notice tone="warn">{b.reason}</Notice>}
        <strong>{b.title}</strong>
        <p className="small" style={{ margin: 0 }}>
          {b.brief}
        </p>
        {b.points.length ? (
          <div>
            <span className="field-label">It would build on</span>
            <ul style={{ margin: "0.3rem 0 0", paddingLeft: "1.1rem" }}>
              {b.points.map((p) => (
                <li key={p.item_ref} className="small">
                  {p.text.slice(0, 280)}
                  {p.text.length > 280 ? "…" : ""}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
        <dl className="kv">
          {rows
            .filter(([, v]) => v.length)
            .map(([k, v]) => (
              <div key={k} style={{ display: "contents" }}>
                <dt>{k}</dt>
                <dd>{v.join(" · ")}</dd>
              </div>
            ))}
        </dl>
        {b.not_followed.length ? (
          <div data-testid={`${testId}-not-followed`}>
            <span className="field-label">Not followed</span>
            <ul style={{ margin: "0.3rem 0 0", paddingLeft: "1.1rem" }}>
              {b.not_followed.map((x, i) => (
                <li key={i} className="small">
                  {x.text ? `"${x.text}": ` : ""}
                  {x.why}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
        <details className="fold">
          <summary className="small">Other titles that were weighed</summary>
          <ul style={{ margin: 0, paddingLeft: "1.1rem" }}>
            {b.ideas
              .filter((i) => !i.chosen)
              .map((i) => (
                <li key={i.title} className="small">
                  {i.title} <span className="muted">· {i.angle}</span>
                </li>
              ))}
          </ul>
        </details>
      </div>
    </section>
  );
}
