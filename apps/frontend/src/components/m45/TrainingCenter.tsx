"use client";

/**
 * /intelligence/center and /intelligence/feedback (Mission 45, addendum part 3; PROPOSED): what is known about one brand on one page,
 * and everything people said with where it led. Every figure is counted by the backend from the store of the page it links to; one that
 * nobody recorded reads "not reported". Nothing is changed here: each link leads to the page where it is decided.
 */
import Link from "next/link";
import { useCallback, useState, type ReactNode } from "react";
import type { AllFeedback, TrainingCenter } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { ABOUT_TEXT, LED_TEXT, PAGE, ledHref, trainingCenterApi } from "../../lib/training-center-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ConnectedOnly, Pager, ScopeBar, useWorkspaceScope } from "../m37/common";
import { SectionGate } from "../m41/common";
import { NoBrandInScope, ToneBadge } from "../m41ld/common";
import type { IconName } from "../ui/Icon";
import { useShellStatus } from "../shell/ShellStatus";
import { FilterRow, FilterSelect } from "../ui/kit";
import { EmptyState, KpiCard, Notice, PageHeader } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";

/** Somebody signed in for a client: the pages of the installation are closed for them, so nothing leads there. */
const useOwn = () => useShellStatus().portal.data?.portal === "client";

const NOT = "not reported";
const when = (at: string | null) => (at ? formatUtc(at) : NOT);
const n = (v: number, one: string, many: string) => `${v} ${v === 1 ? one : many}`;

function Page({ mode, header, what, testId, children }: { mode: ApiMode; header: ReactNode; what: string; testId: string; children: (brand: string, tenant: string | null) => ReactNode }) {
  const scope = useWorkspaceScope(mode);
  if (mode === "offline-demo")
    return (
      <>
        {header}
        <ConnectedOnly what={what} />
      </>
    );
  return (
    <ResourceGate resources={[scope.ctx]} header={header} loadingLabel="Loading…" rows={1}>
      {() => (
        <>
          {header}
          <ScopeBar scope={scope} testId={`${testId}-scope`} />
          {scope.brandId ? <div key={`${scope.tenantId}|${scope.brandId}`}>{children(scope.brandId, scope.tenantParam)}</div> : <NoBrandInScope scope={scope} testId={`${testId}-no-brand`} />}
        </>
      )}
    </ResourceGate>
  );
}

export function TrainingCenterView({ mode }: { mode: ApiMode }) {
  return (
    <Page mode={mode} what="This overview" testId="center" header={<PageHeader eyebrow="Intelligence" title="Intelligence and Training Center" subtitle="What is known about this brand, what waits for a person, and what the last pieces were given." />}>
      {(brand, tenant) => <Overview mode={mode} brand={brand} tenant={tenant} />}
    </Page>
  );
}

function Figure({ href, label, value, note, icon, tone, id }: { href: string; label: string; value: ReactNode; note: string; icon: IconName; tone?: "green" | "amber" | "red"; id: string }) {
  return (
    <Link href={href} style={{ color: "inherit", textDecoration: "none", display: "block" }} data-testid={`center-${id}`}>
      <KpiCard icon={icon} label={label} value={value} note={note} tone={tone} />
    </Link>
  );
}

function Overview({ mode, brand, tenant }: { mode: ApiMode; brand: string; tenant: string | null }) {
  const own = useOwn();
  const load = useCallback(() => trainingCenterApi.overview(brand, tenant), [brand, tenant]);
  const s = useSandbox<TrainingCenter>(mode, load);
  return (
    <SectionGate state={s.state} retry={s.retry} what="The overview" testId="center-state">
      {(d) => {
        const doc = d.documents;
        const least = d.feedback.more ? "at least " : "";
        return (
          <div className="stack" data-testid="center">
            {!d.client_knowledge_allowed && doc.in_use ? (
              <Notice tone="warn">
                This brand may not read the knowledge of its client yet, so its pieces are made without it. <Link href="/intelligence/knowledge">Allow it</Link>
              </Notice>
            ) : null}
            <div className="grid grid-kpi">
              <Figure id="in-use" href="/intelligence/library" icon="database" label="Documents in use" value={doc.in_use} note={doc.changed_at ? `last change ${formatUtc(doc.changed_at)}` : "nothing was fed yet"} />
              <Figure id="to-approve" href="/intelligence/library" icon="inbox" label="Waiting for approval" value={doc.to_approve} tone={doc.to_approve ? "amber" : undefined} note="another person than the one who fed it decides" />
              {doc.ai_undecided ? <Figure id="ai-use" href="/intelligence/sources#ai-use-h" icon="lock" label="Held back from AI" value={doc.ai_undecided} tone="amber" note="nobody said yet whether AI may read them" /> : null}
              <Figure id="failed" href="/intelligence/feed" icon="alert" label="Could not be read" value={doc.failed} tone={doc.failed ? "red" : undefined} note={d.work.running ? `${n(d.work.running, "file is", "files are")} being read now` : "nothing is being read now"} />
              <Figure id="sources" href="/intelligence/sources" icon="globe" label="Sources read by themselves" value={d.sources.active} tone={d.sources.failing ? "red" : undefined} note={d.sources.failing ? `${n(d.sources.failing, "has", "have")} a fault` : `last read: ${when(d.sources.last_read_at)}`} />
              <Figure id="feedback" href="/intelligence/feedback" icon="users" label="Feedback without a decision" value={`${least}${d.feedback.open}`} tone={d.feedback.open ? "amber" : undefined} note={`of ${least}${d.feedback.total} in all`} />
              {d.learning ? <Figure id="learning" href="/learning" icon="cpu" label="Learning proposals waiting" value={d.learning.waiting} tone={d.learning.waiting ? "amber" : undefined} note={`${d.learning.applied} in use for the next pieces`} /> : null}
            </div>

            <section className="card" aria-labelledby="center-company-h">
              <div className="card-head">
                <div>
                  <h2 id="center-company-h">Research about the company</h2>
                  <p>Read approved websites back over years, review what they say, and ask about it with the sources named.</p>
                </div>
                <Link className="btn" href="/intelligence/company" data-testid="center-company">Open the company research</Link>
              </div>
            </section>

            {d.known ? (
              <section className="card" aria-labelledby="center-known-h">
                <div className="card-head">
                  <div>
                    <h2 id="center-known-h">What an agent can use for this brand</h2>
                    <p>Approved and valid now.</p>
                  </div>
                </div>
                <div className="card-body">
                  <dl className="kv" data-testid="center-known">
                    <Known href="/workspace/niches" label="Shared knowledge of its subjects" value={n(d.known.category, "entry", "entries")} />
                    <Known href="/intelligence/library" label="Knowledge of the client" value={d.client_knowledge_allowed ? n(d.known.client, "entry", "entries") : "not allowed for this brand"} />
                    <Known href="/memory" label="Memory of the brand" value={<>{n(d.known.brand, "entry", "entries")}{d.memory_waiting ? <>, <Link href="/workspace?tab=knowledge" data-testid="center-memory-waiting">{d.memory_waiting} waiting for a review</Link></> : null}</>} />
                    <Known href="/intelligence" label="Competitors and trends" value={n(d.known.market, "entry", "entries")} />
                    <Known href="/creative/references" label="Approved references" value={`${d.references.approved}${d.references.waiting ? `, ${d.references.waiting} waiting for a decision` : ""}`} />
                    <Known href="/workspace?tab=brand" label="How the brand speaks" value={d.known.voice ? "written down" : "not written down yet"} />
                    <Known href="/calendar" label="Approved events, search words and seasons" value={n(d.known.plans, "entry", "entries")} />
                    <Known href="/policy" label="Own rules" value={n(d.known.rules, "version", "versions")} />
                    <Known href="/analytics" label="Measured pieces" value={String(d.known.results)} />
                    {d.instruction_drafts !== null ? <Known href={own ? null : "/prompts"} label="Drafts of instructions" value={`${d.instruction_drafts} open${own ? ", kept by the platform's team" : ""}`} /> : null}
                  </dl>
                </div>
              </section>
            ) : null}

            <section className="card" aria-labelledby="center-used-h">
              <div className="card-head">
                <div>
                  <h2 id="center-used-h">What the last pieces were given</h2>
                  <p>Open a piece to see every entry, its version and why it was found.</p>
                </div>
              </div>
              {d.last_pieces.length ? (
                <ul className="list" data-testid="center-pieces">
                  {d.last_pieces.map((x) => (
                    <li key={x.execution_id} className="list-row">
                      <div className="grow">
                        <div className="list-title">{d.team ? <Link href={`/intelligence/why?execution_id=${x.execution_id}`}>{x.title ?? "Piece without a title"}</Link> : (x.title ?? "Piece without a title")}</div>
                        <div className="list-sub">
                          {x.given ? `${n(x.given, "entry", "entries")} given, ${x.named} named in the text` : "entries were found, none was given"} · {formatUtc(x.used_at)}
                        </div>
                      </div>
                    </li>
                  ))}
                </ul>
              ) : (
                <EmptyState icon="file" title="No piece used knowledge yet" testId="center-no-pieces">
                  As soon as a piece is made for this brand, it stands here with what it was given.
                </EmptyState>
              )}
            </section>
            <p className="small muted" data-testid="center-asked">
              Questions people tried in the last 30 days: {d.questions_30_days.n}. <Link href="/intelligence/playground">Ask what is known</Link>
            </p>
          </div>
        );
      }}
    </SectionGate>
  );
}

function Known({ href, label, value }: { href: string | null; label: string; value: ReactNode }) {
  return (
    <>
      <dt>
        {href ? <Link href={href}>{label}</Link> : label}
      </dt>
      <dd>{value}</dd>
    </>
  );
}

export function AllFeedbackView({ mode }: { mode: ApiMode }) {
  return (
    <Page mode={mode} what="The page of all feedback" testId="feedback" header={<PageHeader eyebrow="Intelligence" title="Feedback" subtitle="Everything people said about pieces, references, knowledge and instructions of this brand, and where it led." />}>
      {(brand, tenant) => <Feedback mode={mode} brand={brand} tenant={tenant} />}
    </Page>
  );
}

function Feedback({ mode, brand, tenant }: { mode: ApiMode; brand: string; tenant: string | null }) {
  const own = useOwn();
  const [f, setF] = useState({ about: "", state: "", offset: 0 });
  const load = useCallback(() => trainingCenterApi.feedback({ brand_id: brand, tenant_id: tenant, ...f }), [brand, tenant, f]);
  const s = useSandbox<AllFeedback>(mode, load);
  return (
    <SectionGate state={s.state} retry={s.retry} what="Feedback" testId="feedback-state">
      {(d) => (
        <div className="stack" data-testid="feedback">
          <FilterRow count={`${d.more ? "at least " : ""}${d.matching} of ${d.total}`} onReset={f.about || f.state ? () => setF({ about: "", state: "", offset: 0 }) : undefined} testId="feedback-filters">
            <FilterSelect label="About" value={f.about} testId="feedback-about" onChange={(about) => setF({ ...f, about, offset: 0 })} options={[{ value: "", label: "Everything" }, ...Object.entries(d.counts).map(([k, c]) => ({ value: k, label: `${ABOUT_TEXT[k] ?? k} (${c})` }))]} />
            <FilterSelect label="Where it led" value={f.state} testId="feedback-led" onChange={(state) => setF({ ...f, state, offset: 0 })} options={[{ value: "", label: "Everything" }, ...Object.entries(LED_TEXT).map(([value, t]) => ({ value, label: t.label }))]} />
          </FilterRow>
          {d.items.length ? (
            <section className="card">
              <ul className="list" data-testid="feedback-list">
                {d.items.map((x) => {
                  const to = ledHref(x.led_to, d.team, tenant, own);
                  const led = LED_TEXT[x.led_to.state];
                  return (
                    <li key={x.id} className="list-row" data-testid="feedback-row" data-about={x.about} data-led={x.led_to.state} style={{ alignItems: "start" }}>
                      <div className="grow">
                        <div className="list-title" style={{ whiteSpace: "normal", overflowWrap: "anywhere" }}>{x.said ?? "No words were written."}</div>
                        <div className="list-sub" style={{ whiteSpace: "normal" }}>
                          {x.kind_text}
                          {x.yours ? " by you" : ""} · {x.subject ?? (x.about === "piece" ? "a piece" : "no title")}
                          {x.version ? `, version ${x.version}` : ""} · {formatUtc(x.at)}
                          {x.practice ? " · practice, not a real piece" : ""}
                        </div>
                        <div className="small" style={{ marginTop: "0.25rem" }}>
                          {x.led_to.text} {to ? <Link href={to.href}>{to.text}</Link> : null}
                        </div>
                      </div>
                      <ToneBadge tone={led?.tone ?? "idle"}>{led?.label ?? x.led_to.state}</ToneBadge>
                    </li>
                  );
                })}
              </ul>
            </section>
          ) : (
            <EmptyState icon="users" title={d.total ? "Nothing fits this choice" : "Nobody said anything yet"} testId="feedback-empty">
              {d.total ? "Choose another part above." : d.team ? "Say what is good or wrong on the page of a piece, or decide about a reference or a document." : "What you say about a piece of your brand stands here, with what became of it."}
            </EmptyState>
          )}
          <Pager total={d.matching} limit={PAGE} offset={f.offset} onChange={(offset) => setF({ ...f, offset })} testId="feedback-pager" />
        </div>
      )}
    </SectionGate>
  );
}
