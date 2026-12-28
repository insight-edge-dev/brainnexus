"use client";

/** /intelligence/work (Mission 45): every workflow, agent, ability and tool with what it depends on and whether it really works. */
import { useCallback, useState, type ReactNode } from "react";
import type { ContentFormat, RoleExampleList, WorkAbility, WorkAgent, WorkFlow, WorkRegistry, WorkTool } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { versionText } from "../../lib/plain-text";
import { useSandbox } from "../../lib/use-sandbox";
import { STATE_TONE, names, pick, roleExamples, workRegistry, type Kind, type Part } from "../../lib/work-registry";
import { ActionError, ConnectedOnly, ScopeBar, useWorkspaceScope } from "../m37/common";
import { LdHeader, NoBrandInScope, ToneBadge } from "../m41ld/common";
import { DataTable, Drawer, FilterRow, FilterSelect, type Column } from "../ui/kit";
import { EmptyState, KpiCard } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { Segments } from "../ui/surface";
import { EngineResults } from "./EngineResults";
import { ResourceUse } from "./ResourceUse";
import { RoleExamples, RolesJudged } from "./RoleExamples";

function Header() {
  return (
    <LdHeader
      area="client"
      title="How the work runs"
      subtitle="Every workflow, agent, ability and tool, what each depends on, and whether it really works today. The states come from what the system can reach, nobody types them in."
    />
  );
}

export function WorkRegistryView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="How the work runs" />
      </>
    );
  return <Connected mode={mode} />;
}

function Connected({ mode }: { mode: ApiMode }) {
  const scope = useWorkspaceScope(mode);
  return (
    <ResourceGate resources={[scope.ctx]} header={<Header />} loadingLabel="Loading your memberships…" rows={1}>
      {() => (
        <>
          <Header />
          <ScopeBar scope={scope} testId="work-scope" />
          {scope.tenantId && scope.brandId ? (
            <>
              <Registry key={`${scope.tenantId}|${scope.brandId}`} mode={mode} brand={scope.brandId} tenant={scope.tenantParam} />
              <EngineResults key={`engines|${scope.tenantId}|${scope.brandId}`} mode={mode} brand={scope.brandId} tenant={scope.tenantParam} platform={scope.admin} roles={scope.roles} />
              <ResourceUse key={`use|${scope.tenantId}|${scope.brandId}`} mode={mode} brand={scope.brandId} tenant={scope.tenantParam} />
            </>
          ) : (
            <NoBrandInScope scope={scope} testId="work-no-brand" />
          )}
        </>
      )}
    </ResourceGate>
  );
}

/** A part for every platform belongs to each of them; work inside the application belongs to none. */
const fits = (c: WorkAbility, platform: string, format: string, formats: ContentFormat[]) =>
  !platform || (format ? c.formats.includes(format) : formats.some((f) => f.platform === platform && c.formats.includes(f.key)));

/** The figure of the chosen platform, or in words that there is none; never an empty place. */
function figureText(c: WorkAbility, platform: string): ReactNode {
  const at = (c.figures ?? []).filter((f) => !platform || f.platform === platform);
  const some = at.filter((f) => f.names.length);
  if (some.length) return platform ? some[0].names.join(", ") : some.map((f) => `${f.platform}: ${f.names.join(", ")}`).join("; ");
  return <span className="muted">No figure. {new Set(at.map((f) => f.gap)).size === 1 ? at[0]?.gap : "The details say why, per platform."}</span>;
}

function Figures({ x }: { x: WorkAbility }) {
  const by = new Map<string, string[]>(); // platforms with the same answer stand together
  for (const f of x.figures ?? []) {
    const text = f.names.length ? f.names.join(", ") : `none. ${f.gap}`;
    by.set(text, [...(by.get(text) ?? []), ...(f.platform ? [f.platform] : [])]);
  }
  return <ul style={{ margin: 0, paddingLeft: "1.1rem" }} data-testid="work-figures">{Array.from(by, ([text, at]) => <li key={text}>{at.length ? `${at.join(", ")}: ` : ""}{text}</li>)}</ul>;
}

const used = (x: { runs: number; last_at?: string | null }) => (x.runs && x.last_at ? `${x.runs}, last ${formatUtc(x.last_at)}` : "not yet");
const state = (x: Part) => <ToneBadge tone={STATE_TONE[x.state]}>{x.state_text}</ToneBadge>;

function Registry({ mode, brand, tenant }: { mode: ApiMode; brand: string; tenant: string | null }) {
  const load = useCallback(() => workRegistry(brand, tenant), [brand, tenant]);
  const res = useSandbox<WorkRegistry>(mode, load);
  const [kind, setKind] = useState<Kind>("workflows");
  const agents = kind === "agents"; // the examples are read when somebody looks at the agents
  const loadExamples = useCallback(() => (agents ? roleExamples(brand, tenant) : Promise.resolve(null)), [agents, brand, tenant]);
  const examples = useSandbox<RoleExampleList | null>(mode, loadExamples);
  const [search, setSearch] = useState("");
  const [only, setOnly] = useState("");
  const [place, setPlace] = useState({ platform: "", format: "" });
  const [open, setOpen] = useState<Part | null>(null);
  return (
    <ResourceGate resources={[res]} header={null} loadingLabel="Loading the workflows and agents…" rows={3}>
      {() => {
        const d = res.state.data as WorkRegistry;
        const works = (x: Part[]) => `${x.filter((p) => p.state === "works").length} work today`;
        const formats = d.formats ?? [];
        const parts = d.abilities.filter((c) => fits(c, place.platform, place.format, formats));
        const items: Part[] = kind === "tools" ? [] : kind === "abilities" ? parts : d[kind];
        const texts = Array.from(new Map(items.map((x) => [x.state, x.state_text])));
        const tools = d.tools.filter((t) => t.name.toLowerCase().includes(search.trim().toLowerCase()));
        const shown = kind === "tools" ? tools.length : pick(items, search, only).length;
        const total = kind === "tools" ? d.tools.length : d[kind].length;
        const row = <T extends Part>(rows: T[], caption: string, columns: Column<T>[]) => (
          <DataTable<T> caption={caption} columns={columns} rows={pick(rows, search, only)} rowKey={(x) => x.id} onOpen={setOpen} openLabel="Details" none={<EmptyState icon="search" title="Nothing fits this choice." testId="work-none" />} testId="work" />
        );
        return (
          <div className="stack section" data-testid="work-registry">
            <div className="grid grid-kpi">
              <KpiCard icon="layers" label="Workflows" value={d.workflows.length} note={works(d.workflows)} />
              <KpiCard icon="users" label="Agents" value={d.agents.length} note={`${works(d.agents)}. An agent is a role, not a running program.`} />
              <KpiCard icon="cpu" label="Abilities" value={d.abilities.length} note={works(d.abilities)} />
              <KpiCard icon="shield" label="Refused tools" value={d.refused_tools.length} note="Times an agent of this brand asked for a tool it may not use" />
            </div>
            <section className="card" aria-label="Workflows, agents, abilities and tools">
              <FilterRow
                search={search}
                onSearch={setSearch}
                count={`${shown} of ${total}`}
                onReset={search || only || place.platform ? () => { setSearch(""); setOnly(""); setPlace({ platform: "", format: "" }); } : undefined}
                testId="work-filters"
              >
                <Segments<Kind>
                  label="What to show"
                  value={kind}
                  onChange={(k) => { setKind(k); setOnly(""); }}
                  options={[{ id: "workflows", label: "Workflows" }, { id: "agents", label: "Agents" }, { id: "abilities", label: "Abilities" }, { id: "tools", label: "Tools" }]}
                  testId="work-kind"
                />
                {kind === "abilities" ? (
                  <>
                    <FilterSelect label="Platform" value={place.platform} onChange={(platform) => { setPlace({ platform, format: "" }); setOnly(""); }} options={[{ value: "", label: "Every platform" }, ...Array.from(new Set(formats.map((f) => f.platform)), (p) => ({ value: p, label: p }))]} testId="work-platform" />
                    {place.platform ? <FilterSelect label="Format" value={place.format} onChange={(format) => { setPlace({ ...place, format }); setOnly(""); }} options={[{ value: "", label: "Every format" }, ...formats.filter((f) => f.platform === place.platform).map((f) => ({ value: f.key, label: f.name }))]} testId="work-format" /> : null}
                  </>
                ) : null}
                {kind === "tools" ? null : <FilterSelect label="State" value={only} onChange={setOnly} options={[{ value: "", label: "Every state" }, ...texts.map(([value, label]) => ({ value, label }))]} testId="work-state" />}
              </FilterRow>
              {kind === "workflows"
                ? row<WorkFlow>(d.workflows, "Workflows", [
                    { id: "n", head: "Workflow", cell: (w) => w.name },
                    { id: "s", head: "State", cell: state },
                    { id: "p", head: "Steps that work", cell: (w) => `${w.steps_that_work} of ${w.steps.length}` },
                    { id: "w", head: "Starts when", cell: (w) => w.starts_when, wide: true },
                    { id: "r", head: "Runs of this brand", cell: used },
                  ])
                : kind === "agents"
                  ? row<WorkAgent>(d.agents, "Agents", [
                      { id: "n", head: "Agent", cell: (a) => <>{a.name}<div className="cell-sub">{a.department}</div></> },
                      { id: "m", head: "What it is for", cell: (a) => <>{a.mission}{a.own_steps_in.length ? null : <div className="cell-sub" data-testid="work-unused">Used by no workflow</div>}</>, wide: true },
                      { id: "s", head: "State", cell: state },
                      { id: "w", head: "Works with the results of", cell: (a) => names(a.waits_for, d.agents).join(", ") || "nobody", wide: true },
                      { id: "r", head: "Steps for this brand", cell: used },
                    ])
                  : kind === "abilities"
                    ? row<WorkAbility>(parts, "Abilities", [
                        { id: "n", head: "Ability", cell: (c) => <>{c.name}<div className="cell-sub">{c.platform}</div></> },
                        { id: "s", head: "State", cell: state },
                        { id: "a", head: "Done by", cell: (c) => c.agent },
                        { id: "f", head: "Figure", cell: (c) => figureText(c, place.platform) },
                        { id: "v", head: "Version", cell: (c) => c.versions.map(versionText).join(", ") || "none", wide: true },
                        { id: "r", head: "Steps for this brand", cell: used },
                      ])
                    : (
                      <DataTable<WorkTool>
                        caption="Tools"
                        rows={tools}
                        rowKey={(t) => t.name}
                        none={<EmptyState icon="search" title="No tool fits this search." />}
                        testId="work"
                        columns={[
                          { id: "n", head: "Tool", cell: (t) => t.name },
                          { id: "a", head: "Allowed for", cell: (t) => t.agents.join(", ") },
                          { id: "u", head: "Used by the ability", cell: (t) => t.used_by.join(", ") || "none that is built" },
                        ]}
                      />
                    )}
            </section>
            {kind === "tools" ? <Refused d={d} /> : null}
            {agents && examples.state.data ? <RolesJudged d={examples.state.data} /> : null}
            {agents && examples.state.error ? <ActionError error={examples.state.error} testId="role-examples-error" /> : null}
            {open ? <Details x={open} d={d} examples={agents ? examples.state.data ?? null : null} onChanged={examples.refresh} onClose={() => setOpen(null)} /> : null}
          </div>
        );
      }}
    </ResourceGate>
  );
}

function Refused({ d }: { d: WorkRegistry }) {
  return (
    <section className="card card-pad stack" data-testid="work-refused">
      <h2 style={{ margin: 0 }}>Refused tools</h2>
      <p className="small muted" style={{ margin: 0 }}>
        An agent may use only the tools on its list. Anything else is refused, the step stops and the refusal is kept.
      </p>
      {d.refused_tools.length === 0 ? (
        <p className="small" style={{ margin: 0 }}>No agent of this brand was refused a tool.</p>
      ) : (
        <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>
          {d.refused_tools.map((r) => (
            <li key={r.execution_id}>
              {formatUtc(r.at)}, {names(r.workflow_id ? [r.workflow_id] : [], d.workflows)[0] ?? "a workflow"}: {r.message ?? "a tool outside its list"}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Details({ x, d, examples, onChanged, onClose }: { x: Part; d: WorkRegistry; examples: RoleExampleList | null; onChanged: () => void; onClose: () => void }) {
  const line = (term: string, value: ReactNode) => (
    <>
      <dt>{term}</dt>
      <dd>{value}</dd>
    </>
  );
  const list = (ids: string[], of: { id: string; name: string }[], none = "none") => names(ids, of).join(", ") || none;
  return (
    <Drawer title={x.name} subtitle={x.state_text} onClose={onClose} testId="work-drawer">
      <div className="stack">
        {"steps" in x ? (
          <ol className="stack" style={{ paddingLeft: "1.2rem", margin: 0 }} data-testid="work-steps">
            {x.steps.map((s) => (
              <li key={s.place} data-state={s.state}>
                <strong>{s.result}</strong> <ToneBadge tone={STATE_TONE[s.state]}>{s.state_text}</ToneBadge>
                <div className="small muted">
                  {s.agent}{s.place > 1 ? ", after the step before" : ""}. Condition: {s.condition}
                </div>
              </li>
            ))}
          </ol>
        ) : null}
        <dl className="kv">
          {"steps" in x ? (
            <>
              {line("Starts when", x.starts_when)}
              {line("When something fails", x.when_it_fails)}
            </>
          ) : null}
          {"waits_for" in x ? (
            <>
              {line("What it is for", x.mission)}
              {line("What it gets", x.gets.join(", "))}
              {line("What it hands over", x.gives.join(", "))}
              {line("Used by workflows", x.used_text)}
              {x.advises_in.length ? line("Can be asked about", list(x.advises_in, d.workflows)) : null}
              {line("Name", x.group === "approved" ? "one of the 48 approved names" : "one of the 17 names added to the approved ones")}
              {line("In charge", x.in_charge)}
              {line("Named tests", x.tests)}
              {line("Department", x.department)}
              {line("May decide", x.may_decide)}
              {line("Works with the results of", list(x.waits_for, d.agents, "nobody"))}
              {line("Its results are used by", list(x.waited_for_by, d.agents, "nobody"))}
              {line("Abilities", list(x.abilities, d.abilities))}
              {line("Allowed tools", x.tools.join(", ") || "none")}
            </>
          ) : null}
          {"agent_id" in x ? (
            <>
              {line("Done by", x.agent)}
              {line("The role gets", d.agents.find((a) => a.id === x.agent_id)?.gets.join(", ") || "not said")}
              {line("The role hands over", d.agents.find((a) => a.id === x.agent_id)?.gives.join(", ") || "not said")}
              {line("Checked by", x.checked_by?.length ? `${list(x.checked_by, d.agents)}; a person approves the finished piece` : "no checking role waits for it; a person approves the finished piece")}
              {x.formats?.length ? line("Part of the formats", (d.formats ?? []).filter((f) => x.formats.includes(f.key)).map((f) => `${f.platform}: ${f.name}`).join("; ")) : null}
              {line("Figures", <Figures x={x} />)}
              {line("What comes back", x.figures?.some((f) => f.names.length) ? "These figures of the finished pieces, and the corrections and decisions of people. A figure belongs to the whole piece; it does not prove what one part did." : "The corrections and decisions of people. There is no figure to learn from.")}
              {line("Version", x.versions.map(versionText).join(", ") || "not built")}
              {line("Automatic tests", x.tests)}
              {line("Way of working", x.versions.length === 0 ? "not built" : x.asks_a_model ? "may ask a model, within the limits of the brand" : "fixed rules, no model")}
              {line("Tools it uses", x.tools.join(", ") || "none")}
            </>
          ) : null}
          {"workflows" in x ? line("Part of" + ("own_steps_in" in x ? " (named for)" : ""), list(x.workflows, d.workflows)) : null}
          {line("Used for this brand", used(x))}
          {line("Reference", <code>{x.id}</code>)}
        </dl>
        {"waits_for" in x && examples ? <RoleExamples d={examples} roleId={x.id} brand={d.brand_id} onDone={onChanged} /> : null}
      </div>
    </Drawer>
  );
}
