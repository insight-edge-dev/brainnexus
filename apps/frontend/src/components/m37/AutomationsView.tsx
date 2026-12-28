"use client";

/**
 * /automations: Automation Studio list and "create from template" (Mission 37; PROPOSED beyond RC4; sandbox, pre-T00).
 * GET /automations?brand_id&status&q · GET /automations/templates · POST /automations.
 * Mission 38: the create form picks target accounts from GET /accounts?brand_id (eligible ones only).
 * An automation is data (a versioned DAG from a closed node catalogue). The studio never executes anything itself:
 * execution is validate → independent approval → activate → run on the backend, in mock mode, publication HELD.
 */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useId, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import { automationHref, automationsApi, microcredits, type Template } from "../../lib/multiclient-client";
import { formatUtc, humanize } from "../../lib/format";
import { countText } from "../../lib/reported";
import { roleBlock, ROLE_REQUIREMENTS } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { EmptyState, PageHeader, StatusBadge } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { AccountPicker, useBrandAccounts } from "../m38/AutomationSettings";
import { NoBrandInScope } from "../m41ld/common";
import { ActionStatus, ConnectedOnly, Pager, RoleNote, ScopeBar, useAction, useWorkspaceScope, type WorkspaceScope } from "./common";

function Header() {
  return (
    <PageHeader
      eyebrow="Automation Studio"
      title="Automations"
      subtitle="Automations make content by a schedule or a trigger. In each one, claims and quality are checked and a second person approves the result. Publishing is switched off."
      actions={
        <Link className="btn" href="/factory">
          Pieces at the same time
        </Link>
      }
    />
  );
}

export function AutomationsView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="Automation Studio" />
      </>
    );
  return <Connected mode={mode} />;
}

const STATUSES = ["draft", "active", "paused", "archived"];

function Connected({ mode }: { mode: ApiMode }) {
  const scope = useWorkspaceScope(mode);
  return (
    <ResourceGate resources={[scope.ctx, scope.client]} header={<Header />} loadingLabel="Loading Automation Studio…" rows={2}>
      {() => (
        <>
          <Header />
          <section className="card" aria-label="Scope">
            <ScopeBar scope={scope} testId="auto-scope" />
          </section>
          {scope.brandId ? <List mode={mode} scope={scope} brandId={scope.brandId} /> : <NoBrandInScope scope={scope} testId="auto-no-brand" />}
        </>
      )}
    </ResourceGate>
  );
}

function List({ mode, scope, brandId }: { mode: ApiMode; scope: WorkspaceScope; brandId: string }) {
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  const [creating, setCreating] = useState(false);
  const ids = { s: useId(), q: useId() };
  const tp = scope.tenantParam;
  const load = useCallback(() => automationsApi.list(tp, { brand_id: brandId, status, q, limit: 25, offset }), [tp, brandId, status, q, offset]);
  const list = useSandbox(mode, load);
  const block = roleBlock(scope.roles, ROLE_REQUIREMENTS.automationAuthor);
  return (
    <section className="card mt-2" aria-labelledby="auto-h">
      <div className="card-head">
        <h2 id="auto-h">Automations</h2>
        <button type="button" className="btn btn-primary" data-testid="auto-create-open" disabled={!!block} aria-expanded={creating} onClick={() => setCreating((v) => !v)}>
          {creating ? "Close" : "New from template"}
        </button>
      </div>
      <div className="card-body">
        <RoleNote reason={block} testId="auto-role-note" />
      </div>
      {creating ? <CreateFromTemplate mode={mode} tp={tp} brandId={brandId} property={scope.property} /> : null}
      <div className="toolbar">
        <div className="field">
          <label htmlFor={ids.s}>Status</label>
          <select id={ids.s} className="select" data-testid="auto-filter-status" value={status} onChange={(e) => (setOffset(0), setStatus(e.target.value))}>
            <option value="">All</option>
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {humanize(s)}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={ids.q}>Search</label>
          <input id={ids.q} className="input" data-testid="auto-filter-q" value={q} maxLength={100} placeholder="Name" onChange={(e) => (setOffset(0), setQ(e.target.value))} />
        </div>
      </div>
      <ResourceGate resources={[list]} header={null} loadingLabel="Loading automations…" rows={1}>
        {() => {
          const l = list.state.data!;
          return l.items.length === 0 ? (
            <EmptyState title="No automations" testId="auto-empty">
              {status || q ? "Change the filters." : "Create the first automation from a template."}
            </EmptyState>
          ) : (
            <>
              <div className="table-wrap">
                <table className="data-table" data-testid="auto-table">
                  <thead>
                    <tr>
                      <th scope="col">Automation</th>
                      <th scope="col">Status</th>
                      <th scope="col">Versions</th>
                      <th scope="col" className="num">Runs</th>
                      <th scope="col">Last run</th>
                    </tr>
                  </thead>
                  <tbody>
                    {l.items.map((a) => (
                      <tr key={a.automation_id} data-testid="auto-row" data-status={a.status}>
                        <th scope="row">
                          <Link href={automationHref(a.automation_id, tp, brandId)} className="cell-title" data-testid="auto-link">
                            {a.name}
                          </Link>
                          <div className="cell-sub">{humanize(a.template_id)}</div>
                        </th>
                        <td data-label="Status">
                          <StatusBadge value={a.status} label={humanize(a.status)} />
                        </td>
                        <td className="small" data-label="Versions">
                          <span>
                            latest {a.latest_version} · approved {a.approved_version ?? "none"}
                          </span>
                        </td>
                        <td className="num" data-label="Runs">{countText(a.runs)}</td>
                        <td data-label="Last run">{a.last_run_at ? formatUtc(a.last_run_at) : a.runs === 0 ? "never" : "not reported"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="card-foot">
                <Pager total={l.total} limit={l.limit} offset={l.offset} onChange={setOffset} testId="auto-pager" />
              </div>
            </>
          );
        }}
      </ResourceGate>
    </section>
  );
}

function CreateFromTemplate({ mode, tp, brandId, property }: { mode: ApiMode; tp: string | null; brandId: string; property: string | null }) {
  const templates = useSandbox<{ items: Template[] }>(mode, automationsApi.templates);
  const [tpl, setTpl] = useState("");
  const [name, setName] = useState("");
  const [topic, setTopic] = useState("");
  const [accountIds, setAccountIds] = useState<string[]>([]);
  const accounts = useBrandAccounts(mode, tp, brandId, property);
  const format = templates.state.data?.items.find((t) => t.template_id === tpl)?.content_format ?? "";
  const a = useAction();
  const router = useRouter();
  const id = useId();
  const errs = [!tpl ? "Choose a template" : null, !name.trim() ? "Name: required" : null, topic && topic.trim().length < 3 ? "Topic hint: at least 3 characters" : null, property && !accountIds.length ? "Choose an account of your property: an automation without one belongs to the whole brand" : null].filter((x): x is string => !!x);
  return (
    <form
      className="card-body stack"
      data-testid="auto-create"
      aria-labelledby={`${id}-h`}
      onSubmit={(e) => {
        e.preventDefault();
        if (errs.length) return;
        void a.run(async () => {
          const settings = { ...(topic.trim() ? { topic_hint: topic.trim() } : {}), ...(accountIds.length ? { account_ids: accountIds } : {}) };
          const r = await automationsApi.create(tp, { brand_id: brandId, name: name.trim(), template_id: tpl, ...(Object.keys(settings).length ? { settings } : {}) });
          router.push(automationHref(r.automation_id, tp, brandId));
          return `Automation ${r.name} created as draft v${r.latest_version}.`;
        });
      }}
    >
      <h3 id={`${id}-h`}>Create from a template</h3>
      <ResourceGate resources={[templates]} header={null} loadingLabel="Loading templates…" rows={1}>
        {() => (
          <fieldset style={{ border: 0, padding: 0, margin: 0 }}>
            <legend className="field-label">Template</legend>
            <div className="grid grid-3" data-testid="auto-templates">
              {templates.state.data!.items.map((t) => (
                <label key={t.template_id} className="card card-pad" style={{ cursor: "pointer", outline: tpl === t.template_id ? "2px solid var(--primary)" : undefined }} data-testid="auto-template">
                  <input
                    type="radio"
                    name={`${id}-tpl`}
                    value={t.template_id}
                    checked={tpl === t.template_id}
                    onChange={() => {
                      setTpl(t.template_id);
                      setAccountIds([]);
                    }}
                    className="sr-only"
                  />
                  <strong>{t.label}</strong>
                  <div className="small muted">
                    {humanize(t.content_format)} · {t.pipeline} pipeline · {t.definition.nodes.length} nodes
                  </div>
                  <div className="small">
                    Configured ceiling, not a price: {microcredits(t.estimate?.ceiling_microcredits)}
                  </div>
                </label>
              ))}
            </div>
          </fieldset>
        )}
      </ResourceGate>
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-n`}>Name</label>
          <input id={`${id}-n`} className="input" data-testid="auto-name" value={name} maxLength={160} onChange={(e) => setName(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-t`}>Topic hint (optional)</label>
          <input id={`${id}-t`} className="input" data-testid="auto-topic" value={topic} maxLength={200} onChange={(e) => setTopic(e.target.value)} />
        </div>
      </div>
      {tpl ? (
        <AccountPicker accounts={accounts.state.data?.items ?? null} brandId={brandId} format={format} value={accountIds} onChange={setAccountIds} testId="auto-create-accounts" />
      ) : (
        <p className="small muted">Choose a template to pick its target accounts.</p>
      )}
      {errs.length ? (
        <ul className="muted" data-testid="auto-create-errors">
          {errs.map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
      ) : null}
      <div>
        <button type="submit" className="btn btn-primary" data-testid="auto-create-submit" disabled={a.busy || errs.length > 0}>
          Create draft
        </button>
      </div>
      <ActionStatus a={a} testId="auto-create" />
    </form>
  );
}
