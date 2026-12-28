"use client";

/**
 * What one person may see and do: chosen brands or single properties, each with its own role and end date (Mission 45, T17).
 * The backend applies a change to the person's next request, also in windows that are already open.
 */
import { useCallback, useId, useState } from "react";
import type { ClientLaunch, MemberAccess as Access, MemberAccessIn } from "../../contracts/generated";
import { ACCESS_ROLE, launchApi } from "../../lib/launch-client";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { clientsApi, type TeamMember } from "../../lib/multiclient-client";
import { withKind } from "../../lib/property-kind";
import { rolesText } from "../../lib/role-names";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError, ActionStatus, ReasonDialog, useAction, type WorkspaceScope } from "../m37/common";
import { EmptyState, LoadingState, StatusBadge } from "../ui/primitives";

type Role = Access["possible_roles"][number];
interface Row { role: Role; until: string; iso: string | null }
type Rows = Record<string, Row>; // "brand" or "brand|property"

const FOR_PROPERTY: readonly Role[] = ["viewer", "analyst", "approver"];
/** The person's own calendar day of an end date, for a date field. */
export function dayOf(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
/** The end of the chosen day; an untouched date keeps its exact time. */
export function endOf(day: string, before: string | null): string | null {
  if (!day) return null;
  return before && dayOf(before) === day ? before : new Date(`${day}T23:59:59`).toISOString();
}

export function MemberAccessPanel({ mode, tid, actor, self, onClose, onChanged }: { mode: ApiMode; tid: string; actor: string; self: boolean; onClose: () => void; onChanged: () => void }) {
  const load = useCallback(() => Promise.all([launchApi.access(tid, actor), launchApi.launch(tid)]).then(([m, l]) => ({ m, l })), [tid, actor]);
  const got = useSandbox<{ m: Access; l: ClientLaunch }>(mode, load);
  const a = useAction();
  const data = got.state.data;
  const m = data?.m;
  return (
    <section className="card" data-testid="access-panel" data-actor={actor} aria-label={`Access of ${m?.display_name ?? actor}`}>
      <div className="card-head">
        <div>
          <h2>Access of {m?.display_name ?? actor}</h2>
          {m ? <p>Team roles: {rolesText(m.roles)}. Access can never give more than these roles.</p> : null}
        </div>
        <button type="button" className="btn btn-sm" data-testid="access-close" onClick={onClose}>Close</button>
      </div>
      <div className="card-body stack">
        {got.state.status === "error" && !data ? (
          <>
            <ActionError error={got.state.error} testId="access-error" />
            <div><button type="button" className="btn btn-sm" onClick={got.retry}>Try again</button></div>
          </>
        ) : !data || !m ? (
          <LoadingState label="Loading the access…" rows={3} />
        ) : (
          <>
            <Now m={m} />
            {m.only_property ? (
              <p className="small" data-testid="access-only-property" style={{ margin: 0 }}>
                This account itself is limited to {pageOf(data.l, m.only_property.property_id)}. Whatever is given here counts only there, also when it is given for a whole brand.
              </p>
            ) : null}
            {m.roles.includes("tenant_admin") || (m.roles.length === 1 && m.roles[0] === "billing_approver") ? (
              <p className="small muted" data-testid="access-admin" style={{ margin: 0 }}>{m.roles.includes("tenant_admin") ? "An administrator" : "A billing approver"} works for the whole client. To limit this person, change the team role first.</p>
            ) : self ? (
              <p className="small muted" data-testid="access-self" style={{ margin: 0 }}>Nobody changes their own access. Another administrator does it.</p>
            ) : m.status === "removed" ? null : (
              <Form
                key={m.version}
                m={m}
                l={data.l}
                busy={a.busy}
                onSave={(body) => void a.run(async () => { await launchApi.setAccess(tid, actor, body); return "Saved. It counts from this person's next click."; }).then((ok) => { got.refresh(); if (ok) onChanged(); })}
              />
            )}
            <ActionStatus a={a} testId="access" />
            <Grants m={m} l={data.l} busy={a.busy} may={!self} onWithdraw={(grant, reason) => void a.run(async () => { await launchApi.withdraw(tid, actor, grant, reason); return "Withdrawn. It ends with this person's next click."; }).then((ok) => { got.refresh(); if (ok) onChanged(); })} />
          </>
        )}
      </div>
    </section>
  );
}

function Now({ m }: { m: Access }) {
  const active = m.grants.filter((g) => g.state === "active").length;
  return (
    <p data-testid="access-now" data-ended={m.ended ? "yes" : "no"} style={{ margin: 0 }}>
      <strong>{m.ended ? "The access has ended." : m.whole_client ? "Sees every brand, also new ones." : m.access_mode === "all" ? `Sees one brand: ${m.brand_id}.` : active === 0 ? "Sees no brand at the moment." : `Sees ${active === 1 ? "one chosen area" : `${active} chosen areas`}${m.include_new_brands ? " and every new brand" : ""}.`}</strong>
      {m.access_expires_at && !m.ended ? ` Everything ends on ${formatUtc(m.access_expires_at)}.` : ""}
    </p>
  );
}

function Form({ m, l, busy, onSave }: { m: Access; l: ClientLaunch; busy: boolean; onSave: (b: MemberAccessIn) => void }) {
  const id = useId();
  const roles = m.possible_roles;
  const first: Role = roles.includes("full") ? "full" : (roles[0] ?? "viewer");
  const only = m.only_property;
  const brands = l.brands.filter((b) => b.status !== "archived" && (!only || b.brand_id === only.brand_id));
  const [rows, setRows] = useState<Rows>(() => {
    if (m.access_mode === "all") return Object.fromEntries(brands.filter((b) => m.brand_id === null || b.brand_id === m.brand_id).map((b) => [b.brand_id, { role: first, until: "", iso: null }]));
    return Object.fromEntries(m.grants.filter((g) => g.state === "active").map((g) => [g.property_id ? `${g.brand_id}|${g.property_id}` : g.brand_id, { role: g.role, until: dayOf(g.expires_at), iso: g.expires_at }]));
  });
  const [fresh, setFresh] = useState(m.access_mode === "all" ? m.brand_id === null : m.include_new_brands);
  const [freshRole, setFreshRole] = useState<Role>(m.include_role ?? first);
  const [end, setEnd] = useState(dayOf(m.access_expires_at));
  const [asking, setAsking] = useState(false);
  const today = dayOf(new Date().toISOString());
  const past = [end, ...Object.values(rows).map((r) => r.until)].some((d) => d && d < today);
  const put = (k: string, r: Partial<Row> | null) => {
    const next = { ...rows };
    if (r === null) delete next[k];
    else next[k] = { ...(next[k] ?? { role: k.includes("|") ? (roles.find((x) => FOR_PROPERTY.includes(x)) ?? "viewer") : first, until: "", iso: null }), ...r };
    setRows(next);
  };
  if (!roles.length) return <p className="small muted" data-testid="access-no-role">This person has no team role yet. Give one first, then choose the brands.</p>;
  const line = (k: string, label: string, sub?: boolean) => {
    const r = rows[k];
    const can = sub ? roles.filter((x) => FOR_PROPERTY.includes(x)) : roles;
    if (sub && !can.length) return null;
    return (
      <div key={k} className="btn-row" data-testid="access-row" data-key={k} style={{ alignItems: "center", paddingLeft: sub ? "1.5rem" : 0 }}>
        <label className="check-row" style={{ minWidth: 200 }}>
          <input type="checkbox" data-testid={`access-pick-${k}`} checked={!!r} onChange={(e) => put(k, e.target.checked ? {} : null)} /> {label}
        </label>
        {r ? (
          <>
            <select className="select" style={{ width: "auto" }} aria-label={`What this person may do: ${label}`} data-testid={`access-role-${k}`} value={r.role} onChange={(e) => put(k, { role: e.target.value as Role })}>
              {can.map((x) => <option key={x} value={x}>{ACCESS_ROLE[x].label}</option>)}
            </select>
            <label className="small">until <input type="date" className="input" style={{ width: "auto" }} aria-label={`Last day: ${label}`} data-testid={`access-until-${k}`} min={today} value={r.until} onChange={(e) => put(k, { until: e.target.value })} /></label>
          </>
        ) : null}
      </div>
    );
  };
  const body = (reason: string): MemberAccessIn => ({
    expected_version: m.version,
    grants: Object.entries(rows).map(([k, r]) => { const [brand_id, property_id] = k.split("|"); return { brand_id, ...(property_id ? { property_id } : {}), role: r.role, expires_at: endOf(r.until, r.iso) }; }),
    include_new_brands: fresh,
    include_role: fresh ? freshRole : null,
    access_expires_at: endOf(end, m.access_expires_at),
    reason,
  });
  return (
    <>
    <form className="stack" data-testid="access-form" onSubmit={(e) => { e.preventDefault(); if (!past) setAsking(true); }}>
      <div className="btn-row">
        <button type="button" className="btn btn-sm" data-testid="access-all" onClick={() => setRows(Object.fromEntries(brands.map((b) => [b.brand_id, rows[b.brand_id] ?? { role: first, until: "", iso: null }])))}>Choose every brand</button>
        <button type="button" className="btn btn-sm" data-testid="access-none" onClick={() => setRows({})}>Choose none</button>
      </div>
      <fieldset disabled={busy} className="stack" style={{ border: 0, padding: 0, margin: 0 }}>
        <legend className="field-label">Brands and single properties</legend>
        {brands.map((b) => (
          <div key={b.brand_id} className="stack" style={{ gap: "0.35rem" }}>
            {line(b.brand_id, b.name)}
            {l.properties.filter((p) => p.brand_id === b.brand_id && (!only || p.property_id === only.property_id) && p.status !== "archived" && (!rows[b.brand_id] || rows[`${b.brand_id}|${p.property_id}`])).map((p) => line(`${b.brand_id}|${p.property_id}`, `only ${withKind(p.name, p.kind)}`, true))}
          </div>
        ))}
        <ul className="small muted" style={{ margin: 0 }}>{roles.map((r) => <li key={r}><strong>{ACCESS_ROLE[r].label}:</strong> {ACCESS_ROLE[r].what}</li>)}</ul>
        <div className="btn-row" style={{ alignItems: "center" }}>
          <label className="check-row"><input type="checkbox" data-testid="access-new-brands" checked={fresh} onChange={(e) => setFresh(e.target.checked)} /> Also give every brand that is added later</label>
          {fresh ? <select className="select" style={{ width: "auto" }} aria-label="What this person may do in new brands" data-testid="access-new-role" value={freshRole} onChange={(e) => setFreshRole(e.target.value as Role)}>{roles.map((x) => <option key={x} value={x}>{ACCESS_ROLE[x].label}</option>)}</select> : null}
        </div>
        <div className="field" style={{ maxWidth: 260 }}>
          <label htmlFor={`${id}-e`}>All access ends after (optional)</label>
          <input id={`${id}-e`} type="date" className="input" data-testid="access-end" min={today} value={end} onChange={(e) => setEnd(e.target.value)} />
        </div>
      </fieldset>
      {past ? <p className="small muted" style={{ margin: 0 }}>An end date is in the past. To end access now, take the brand off the list.</p> : null}
      <div><button type="submit" className="btn btn-primary" data-testid="access-save" disabled={busy || past}>Save the access…</button></div>
    </form>
      {asking ? (
        <ReasonDialog title={`Change the access of ${m.display_name}?`} confirmLabel="Change" busy={busy} testId="access-dialog" onCancel={() => setAsking(false)} onConfirm={(r) => { setAsking(false); onSave(body(r)); }}>
          <p>{Object.keys(rows).length === 0 && !fresh ? "This person will see no brand of this client." : "What is not on the list is withdrawn at once, also in windows that are open. Work this person started there and that has not finished is stopped."}</p>
        </ReasonDialog>
      ) : null}
    </>
  );
}

const pageOf = (l: ClientLaunch, id: string): string => {
  const p = l.properties.find((x) => x.property_id === id);
  return p ? withKind(p.name, p.kind) : id;
};
const STATE = { active: ["ok", "Active"], ended: ["idle", "Ended"], withdrawn: ["idle", "Withdrawn"] } as const;

function Grants({ m, l, busy, may, onWithdraw }: { m: Access; l: ClientLaunch; busy: boolean; may: boolean; onWithdraw: (grant: string, reason: string) => void }) {
  const [taking, setTaking] = useState<Access["grants"][number] | null>(null);
  if (!m.grants.length) return null;
  const what = (g: Access["grants"][number]) => (g.property_id ? `${g.brand_name}: ${pageOf(l, g.property_id)}` : g.brand_name);
  return (
    <>
      <div className="table-wrap">
        <table data-testid="access-grants">
          <caption className="sr-only">Access given and withdrawn</caption>
          <thead><tr><th scope="col">For</th><th scope="col">May</th><th scope="col">State</th><th scope="col">Given</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
          <tbody>
            {m.grants.map((g) => (
              <tr key={g.grant_id} data-testid="grant-row" data-state={g.state}>
                <td>{what(g)}</td>
                <td>{ACCESS_ROLE[g.role].label}</td>
                <td><StatusBadge value={STATE[g.state][0]} label={STATE[g.state][1]} /><div className="cell-sub">{g.revoked_at ? `${formatUtc(g.revoked_at)} by ${g.revoked_by}: ${g.revoked_reason}` : g.expires_at ? `until ${formatUtc(g.expires_at)}` : ""}</div></td>
                <td className="small">{formatUtc(g.created_at)}<div className="cell-sub">{g.source === "new_brand" ? "automatically with the new brand" : `by ${g.created_by}`}</div></td>
                <td>{g.state === "active" && may ? <button type="button" className="btn btn-sm btn-danger" data-testid="grant-withdraw" disabled={busy} onClick={() => setTaking(g)}>Withdraw</button> : null}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {taking ? (
        <ReasonDialog title={`Withdraw the access to ${what(taking)}?`} confirmLabel="Withdraw" tone="danger" busy={busy} testId="withdraw-dialog" onCancel={() => setTaking(null)} onConfirm={(r) => { const g = taking; setTaking(null); onWithdraw(g.grant_id, r); }}>
          <p>It ends at once, also in windows that are open.</p>
        </ReasonDialog>
      ) : null}
    </>
  );
}

/** The people of the client with a way to each one's access; used in the launch. */
export function PeopleAccess({ mode, scope, onChanged }: { mode: ApiMode; scope: WorkspaceScope; onChanged?: () => void }) {
  const tid = scope.tenantId as string;
  const load = useCallback(() => clientsApi.team(tid), [tid]);
  const team = useSandbox(mode, load);
  const [open, setOpen] = useState<string | null>(null);
  const people = team.state.data?.items.filter((m: TeamMember) => m.status !== "removed");
  return (
    <>
      <section className="card" aria-labelledby="people-h" data-testid="people">
        <div className="card-head"><div><h2 id="people-h">People and access</h2><p>A person sees only the brands chosen here. New brands stay closed unless you say otherwise.</p></div></div>
        <div className="card-body">
          {team.state.status === "error" && !people ? <ActionError error={team.state.error} testId="people-error" /> : !people ? <LoadingState label="Loading the team…" rows={2} /> : people.length === 0 ? <EmptyState title="Nobody yet" testId="people-empty">Invite the first person below.</EmptyState> : (
            <ul className="list">
              {people.map((m) => (
                <li key={m.actor_id} className="list-row" data-testid="person" data-actor={m.actor_id}>
                  <span><strong>{m.display_name || m.actor_id}</strong> <span className="small muted">{rolesText(m.roles ?? [])} · {accessSummary(m)}{m.status !== "active" ? ` · ${m.status}` : ""}</span></span>
                  <button type="button" className="btn btn-sm" data-testid="person-access" onClick={() => setOpen(m.actor_id)}>Access</button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>
      {open ? <MemberAccessPanel key={open} mode={mode} tid={tid} actor={open} self={open === scope.actorId} onClose={() => setOpen(null)} onChanged={() => { team.refresh(); onChanged?.(); }} /> : null}
    </>
  );
}

export function accessSummary(m: Pick<TeamMember, "access_mode" | "access_expires_at" | "include_new_brands" | "brand_id">): string {
  if (m.access_expires_at && new Date(m.access_expires_at).getTime() <= Date.now()) return "access ended";
  const until = m.access_expires_at ? ` until ${formatUtc(m.access_expires_at)}` : "";
  if (m.access_mode === "selected") return `chosen brands${m.include_new_brands ? ", and new ones" : ""}${until}`;
  return `${m.brand_id ? `brand ${m.brand_id}` : "all brands"}${until}`;
}
