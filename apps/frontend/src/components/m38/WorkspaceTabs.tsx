"use client";

/**
 * Mission 38 client-workspace tabs (PROPOSED beyond RC4; sandbox, pre-T00). Lane E routes, hand-typed until the
 * contract is regenerated centrally; every one is under /sandbox/v1/clients/{tenant_id}:
 * - Team           GET /team · POST /team {actor_id, display_name, roles, brand_id} · PATCH /team/{actor_id}
 *                  {roles?, brand_id?, status?, expected_version} (LAST_ADMIN, ROLE_NOT_ALLOWED, VERSION_CONFLICT)
 * - Media library  GET /media?brand_id&kind&limit&offset · previews from GET /creative/assets/{sha}/preview?brand_id
 * - Notifications  GET /notifications?limit&offset&unread · POST /notifications/{id}/read
 * - Audit history  GET /audit?limit&offset&action
 * - Analytics      GET /analytics?month=YYYY-MM (every number may be null = not reported, never 0)
 * The backend authorizes every request; a 403 is shown as "not permitted for this principal".
 * Mission 39 lane G (lane H routes): Team gains invitations, the member lifecycle (suspend / reactivate / remove with
 * a reason and expected_version, plus the member's event history) and account scope (account_ids, narrowing only).
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { BrandOut } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { INLINE_AUDIO_TYPES, INLINE_IMAGE_TYPES, INLINE_VIDEO_TYPES, assetPreviewUrl } from "../../lib/creative-client";
import {
  TEAM_ROLES,
  automationHref,
  mayGive,
  moneyRoleError,
  releaseRoleError,
  clientsApi,
  monthValid,
  type AnalyticsCounts,
  type AuditList,
  type ClientAnalytics,
  type MediaList,
  type MediaRow,
  type NotificationList,
  type TeamList,
  type TeamMember,
} from "../../lib/multiclient-client";
import { formatInt, formatUtc, humanize, shortId } from "../../lib/format";
import { NOT_REPORTED, countText, reported } from "../../lib/reported";
import { roleText, rolesText } from "../../lib/role-names";
import { roleBlock, ROLE_REQUIREMENTS } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { EmptyState, KpiCard, StatusBadge } from "../ui/primitives";
import { SectionState } from "../ui/resource";
import { ActionStatus, Pager, RoleNote, useAction, type WorkspaceScope } from "../m37/common";
import { ExportButton } from "../m45/ExportButton";
import { MemberAccessPanel, accessSummary } from "../m45/MemberAccess";
import { AccountScopeNote, InvitationsPanel, MemberLifecycle, parseAccountIds, type TeamScope } from "../m39/TeamOnboarding";
import { MemberSignIn, PeopleActivityCard, useSignInOutcome, useSignInService } from "../m47/PeopleSignIn";
import { peopleApi } from "../../lib/people-client";

const SAFE_ACTOR = /^[A-Za-z0-9_.:@-]{3,128}$/;

/** Wraps a loader for SectionState (an absent route is an honest "not available", never sample data). */
function avail<T>(p: Promise<T>) {
  return p.then((data) => ({ available: true as const, data }));
}

function total(t: number | null | undefined, n: number): number {
  return typeof t === "number" && Number.isFinite(t) ? t : n;
}

// ---- team ---------------------------------------------------------------------------------------------------------
/** ``offer``: only these roles, without brands (the platform's own people on the page People & access). */
export function TeamTab({ mode, scope, offer, title = "Team" }: { mode: ApiMode; scope: TeamScope; offer?: readonly string[]; title?: string }) {
  const tid = scope.tenantId as string;
  const load = useCallback(() => avail(clientsApi.team(tid)), [tid]);
  const team = useSandbox(mode, load);
  const block = roleBlock(scope.roles, ROLE_REQUIREMENTS.teamAdmin);
  const brands = scope.client.state.data?.brands ?? [];
  const act = useAction();
  const [editing, setEditing] = useState<TeamMember | null>(null);
  const [toggling, setToggling] = useState<TeamMember | null>(null);
  const [addKey, setAddKey] = useState(0);
  const [access, setAccess] = useState<string | null>(null);
  // Mission 47: where the server manages the accounts, one action changes both sides and people come by invitation only
  const service = useSignInService(mode, tid, !block);
  const outcome = useSignInOutcome(tid);
  return (
    <div className="stack" data-testid="ws-team">
      <section className="card" aria-labelledby="team-h">
        <div className="card-head">
          <h2 id="team-h">{title}</h2>
        </div>
        <div className="card-body stack">
          {outcome.view}
          <SectionState state={team.state} retry={team.retry} what="Team" contract="GET /sandbox/v1/clients/{tenant_id}/team" testId="team-state">
            {(d: TeamList) =>
              d.items.length === 0 ? (
                <EmptyState title="No team members reported" testId="team-empty" />
              ) : (
                <div className="table-wrap">
                  <table data-testid="team-table">
                    <thead>
                      <tr>
                        <th scope="col">Member</th>
                        <th scope="col">Roles</th>
                        <th scope="col">Scope</th>
                        <th scope="col">Status</th>
                        <th scope="col">
                          <span className="sr-only">Actions</span>
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {d.items.map((m) => (
                        <tr key={m.actor_id} data-testid="team-row" data-actor={m.actor_id} data-status={m.status ?? ""}>
                          <td>
                            <div className="cell-title">{m.display_name || m.actor_id}</div>
                            <div className="cell-sub">
                              <code>{m.actor_id}</code>
                              {m.actor_id === scope.actorId ? " · you" : ""}
                            </div>
                          </td>
                          <td className="small" data-testid="team-roles">
                            {Array.isArray(m.roles) ? (m.roles.length ? rolesText(m.roles.map(String)) : "none") : NOT_REPORTED}
                          </td>
                          <td className="small" data-testid="team-scope">
                            {m.access_mode === "selected" ? <span data-testid="team-chosen">{accessSummary(m)}</span> : m.brand_id === null ? "All brands" : m.brand_id === undefined ? NOT_REPORTED : m.brand_id}
                            <div className="cell-sub">{Array.isArray(m.account_ids) && m.account_ids.length ? `accounts: ${m.account_ids.join(", ")}` : "all accounts in scope"}</div>
                          </td>
                          <td>
                            {m.status ? <StatusBadge value={m.status} /> : NOT_REPORTED}
                            <div className="cell-sub">{m.updated_at ? `updated ${formatUtc(m.updated_at)}` : ""}</div>
                          </td>
                          <td>
                            <div className="btn-row">
                              <button type="button" className="btn btn-sm" data-testid="team-edit" disabled={!!block || act.busy || typeof m.version !== "number"} onClick={() => setEditing(m)}>
                                Edit
                              </button>
                              {offer ? null : (
                                <button type="button" className="btn btn-sm" data-testid="team-access" disabled={!!block} onClick={() => setAccess(m.actor_id)}>
                                  Access
                                </button>
                              )}
                              {!service && (m.status === "active" || m.status === "disabled") ? (
                                <button
                                  type="button"
                                  className={`btn btn-sm ${m.status === "active" ? "btn-danger" : "btn-success"}`}
                                  data-testid={m.status === "active" ? "team-disable" : "team-enable"}
                                  disabled={!!block || act.busy || typeof m.version !== "number"}
                                  onClick={() => setToggling(m)}
                                >
                                  {m.status === "active" ? "Disable" : "Enable"}
                                </button>
                              ) : null}
                            </div>
                            <MemberLifecycle tid={tid} m={m} block={block} busyOuter={act.busy} onChanged={(r) => (outcome.show(m.actor_id, m.display_name || m.actor_id, r), team.refresh())} />
                            {service && m.status !== "removed" ? <MemberSignIn key={`${m.actor_id}-${m.version ?? 0}`} tid={tid} m={m} service={service} self={m.actor_id === scope.actorId} onOutcome={(r) => outcome.show(m.actor_id, m.display_name || m.actor_id, r)} /> : null}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )
            }
          </SectionState>
          <RoleNote reason={block} testId="team-role-note" />
          <ActionStatus a={act} testId="team-action" />
          {offer ? null : <AccountScopeNote />}
        </div>
      </section>
      {access ? <MemberAccessPanel key={access} mode={mode} tid={tid} actor={access} self={access === scope.actorId} onClose={() => setAccess(null)} onChanged={team.refresh} /> : null}
      {block ? null : <InvitationsPanel mode={mode} scope={scope} service={service} offer={offer} onSignIn={team.refresh} />}
      {editing ? (
        <MemberForm
          key={editing.actor_id}
          brands={brands}
          offer={offer ?? service?.roles}
          plain={!!offer}
          mine={scope.roles}
          member={editing}
          busy={act.busy}
          onCancel={() => setEditing(null)}
          onSubmit={(v) =>
            void act
              .run(async () => {
                const body: Parameters<typeof clientsApi.updateMember>[2] = { expected_version: editing.version as number };
                const name = editing.display_name || editing.actor_id;
                if (JSON.stringify([...v.roles].sort()) !== JSON.stringify([...(editing.roles ?? [])].sort())) {
                  if (service) {
                    const r = await peopleApi.setRoles(tid, editing.actor_id, v.roles, editing.version as number);
                    body.expected_version = r.version;
                    outcome.show(editing.actor_id, name, r.sign_in);
                  } else body.roles = v.roles;
                }
                if (v.brand_id !== (editing.brand_id ?? null)) body.brand_id = v.brand_id;
                if (JSON.stringify(v.account_ids ?? null) !== JSON.stringify(editing.account_ids?.length ? editing.account_ids : null)) body.account_ids = v.account_ids;
                if (Object.keys(body).length === 1) return `Roles of ${name} saved: ${rolesText(v.roles)}. They count from the next sign-in.`;
                const r = await clientsApi.updateMember(tid, editing.actor_id, body);
                return `Member ${r.actor_id} saved (version ${reported(r.version)}).`;
              })
              .then((ok) => {
                if (ok) setEditing(null);
                team.refresh();
              })
          }
        />
      ) : service || offer ? null : (
        <MemberForm
          key={`add-${addKey}`}
          brands={brands}
          mine={scope.roles}
          member={null}
          busy={act.busy}
          disabledReason={block}
          onSubmit={(v) =>
            void act
              .run(async () => {
                const r = await clientsApi.addMember(tid, { actor_id: v.actor_id, display_name: v.display_name, roles: v.roles, brand_id: v.brand_id, ...(v.account_ids ? { account_ids: v.account_ids } : {}) });
                return `Member ${r.actor_id} added.`;
              })
              .then((ok) => {
                if (ok) setAddKey((k) => k + 1);
                team.refresh();
              })
          }
        />
      )}
      {toggling ? (
        <ConfirmDialog
          title={`${toggling.status === "active" ? "Disable" : "Enable"} ${toggling.display_name || toggling.actor_id}?`}
          confirmLabel={toggling.status === "active" ? "Disable member" : "Enable member"}
          confirmTone={toggling.status === "active" ? "danger" : "success"}
          busy={act.busy}
          testId="team-toggle-dialog"
          onCancel={() => setToggling(null)}
          onConfirm={() =>
            void act
              .run(async () => {
                const r = await clientsApi.updateMember(tid, toggling.actor_id, { status: toggling.status === "active" ? "disabled" : "active", expected_version: toggling.version as number });
                return `Member ${r.actor_id} is now ${reported(r.status)}.`;
              })
              .then(() => {
                setToggling(null);
                team.refresh();
              })
          }
        >
          <p>
            {toggling.status === "active"
              ? "A disabled member keeps their history but can no longer act for this client. The last active administrator cannot be disabled (LAST_ADMIN)."
              : "The member regains the roles listed for them."}
          </p>
        </ConfirmDialog>
      ) : null}
      {block || offer || !service ? null : <PeopleActivityCard mode={mode} tenantId={tid} />}
    </div>
  );
}

function MemberForm({
  brands,
  offer,
  plain = false,
  mine,
  member,
  busy,
  disabledReason,
  onSubmit,
  onCancel,
}: {
  brands: BrandOut[];
  offer?: readonly string[];
  plain?: boolean;
  mine: readonly string[] | null | undefined;
  member: TeamMember | null;
  busy: boolean;
  disabledReason?: string | null;
  onSubmit: (v: { actor_id: string; display_name: string; roles: string[]; brand_id: string | null; account_ids: string[] | null }) => void;
  onCancel?: () => void;
}) {
  const id = useId();
  const [actor, setActor] = useState(member?.actor_id ?? "");
  const [name, setName] = useState(member?.display_name ?? "");
  const [roles, setRoles] = useState<string[]>(member?.roles ?? []);
  const [brand, setBrand] = useState<string>(member?.brand_id ?? "");
  const [accounts, setAccounts] = useState<string>((member?.account_ids ?? []).join(", "));
  const acc = parseAccountIds(accounts);
  const editing = !!member;
  const errs = [
    !editing && !SAFE_ACTOR.test(actor.trim()) ? "User ID: 3 to 128 letters, digits or . _ : @ -" : null,
    !editing && !name.trim() ? "Name: write how the person is called" : null,
    roles.length === 0 ? "Roles: choose at least one" : null,
    roles.includes("tenant_admin") && brand ? "An administrator is there for the whole client: choose All brands" : null,
    moneyRoleError(roles, brand),
    releaseRoleError(roles),
    acc.error,
  ].filter((x): x is string => !!x);
  const extra = (member?.roles ?? []).filter((r) => !(TEAM_ROLES as readonly string[]).includes(r));
  return (
    <form
      className="card card-pad stack"
      data-testid={editing ? "team-edit-form" : "team-add-form"}
      aria-labelledby={`${id}-h`}
      onSubmit={(e) => {
        e.preventDefault();
        if (errs.length || disabledReason) return;
        onSubmit({ actor_id: actor.trim(), display_name: name.trim(), roles, brand_id: brand || null, account_ids: acc.ids });
      }}
    >
      <h3 id={`${id}-h`}>{editing ? `Edit ${member.display_name || member.actor_id}` : "Add a team member"}</h3>
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-a`}>User ID</label>
          <input id={`${id}-a`} className="input" data-testid="team-actor" value={actor} maxLength={128} disabled={editing} onChange={(e) => setActor(e.target.value)} />
          <span className="field-hint">The ID under which the sign-in service knows the person (no email address, password or token).</span>
        </div>
        <div className="field">
          <label htmlFor={`${id}-n`}>Name</label>
          <input id={`${id}-n`} className="input" data-testid="team-name" value={name} maxLength={200} disabled={editing} onChange={(e) => setName(e.target.value)} />
        </div>
        {plain ? null : <><div className="field">
          <label htmlFor={`${id}-b`}>Brands the person sees</label>
          <select id={`${id}-b`} className="select" data-testid="team-brand" value={brand} onChange={(e) => setBrand(e.target.value)}>
            <option value="">Every brand of the organization</option>
            {brands.map((b) => (
              <option key={b.brand_id} value={b.brand_id}>
                {b.name} ({b.brand_id})
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-x`}>Only these accounts (optional)</label>
          <input id={`${id}-x`} className="input" data-testid="team-accounts" value={accounts} placeholder="all accounts" onChange={(e) => setAccounts(e.target.value)} />
          <span className="field-hint">IDs of accounts, separated by commas. Empty means every account of the brands above.</span>
        </div></>}
      </div>
      <fieldset className="field" style={{ border: 0, padding: 0, margin: 0 }}>
        <legend className="field-label">Roles</legend>
        <div className="chip-row">
          {TEAM_ROLES.filter((r) => roles.includes(r) || member?.roles?.includes(r) /* taken away by mistake: can be ticked again before saving */ || ((!offer || offer.includes(r)) && mayGive(r, mine))).map((r) => (
            <label key={r} className="check-row">
              <input type="checkbox" data-testid={`team-role-${r}`} checked={roles.includes(r)} onChange={(e) => setRoles(e.target.checked ? [...roles, r] : roles.filter((x) => x !== r))} /> {roleText(r)}
            </label>
          ))}
        </div>
        {extra.length ? <span className="field-hint">Also holds {extra.join(", ")} (not editable here).</span> : null}
        <span className="field-hint">Approvers must be different people from authors; the system refuses self-approval whatever the roles.</span>
      </fieldset>
      {errs.length ? (
        <ul className="muted small" data-testid="team-errors">
          {errs.map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
      ) : null}
      <RoleNote reason={disabledReason ?? null} testId="team-form-role-note" />
      <div className="btn-row">
        <button type="submit" className="btn btn-primary" data-testid={editing ? "team-save" : "team-add"} disabled={busy || errs.length > 0 || !!disabledReason}>
          {editing ? "Save member" : "Add member"}
        </button>
        {onCancel ? (
          <button type="button" className="btn" onClick={onCancel} data-testid="team-edit-cancel">
            Cancel
          </button>
        ) : null}
      </div>
    </form>
  );
}

// ---- media library --------------------------------------------------------------------------------------------
const MEDIA_KINDS = ["image", "video", "audio", "subtitle", "document"];

function bytesText(n: number | null | undefined): string {
  if (typeof n !== "number" || !Number.isFinite(n)) return NOT_REPORTED;
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

function Preview({ m, tenantId }: { m: MediaRow; tenantId: string }) {
  const url = m.brand_id ? assetPreviewUrl(m.brand_id, m.sha256, tenantId) : null;
  const mime = (m.mime ?? "").toLowerCase();
  if (!url) return <div className="media-thumb">no preview</div>;
  if (INLINE_IMAGE_TYPES.has(mime))
    return (
      <div className="media-thumb">
        {/* eslint-disable-next-line @next/next/no-img-element -- same-origin BFF preview of a stored asset */}
        <img src={url} alt={`${m.kind ?? "media"} ${shortId(m.sha256, 10)}`} loading="lazy" data-testid="media-img" />
      </div>
    );
  if (INLINE_VIDEO_TYPES.has(mime))
    return (
      <div className="media-thumb">
        <video src={url} preload="none" controls aria-label={`video ${shortId(m.sha256, 10)}`} data-testid="media-video" />
      </div>
    );
  if (INLINE_AUDIO_TYPES.has(mime))
    return (
      <div className="media-thumb" style={{ padding: "0.5rem" }}>
        <audio src={url} preload="none" controls aria-label={`audio ${shortId(m.sha256, 10)}`} data-testid="media-audio" style={{ width: "100%" }} />
      </div>
    );
  return <div className="media-thumb">{m.mime ? `${m.mime}: no inline preview` : "type not reported"}</div>;
}

export function MediaTab({ mode, scope }: { mode: ApiMode; scope: WorkspaceScope }) {
  const tid = scope.tenantId as string;
  const ids = { k: useId(), b: useId() };
  const [kind, setKind] = useState("");
  const [brand, setBrand] = useState(scope.brandId ?? "");
  const [offset, setOffset] = useState(0);
  const limit = 24;
  const load = useCallback(() => avail(clientsApi.media(tid, { brand_id: brand || undefined, kind: kind || undefined, limit, offset })), [tid, brand, kind, offset]);
  const media = useSandbox(mode, load);
  return (
    <section className="card" aria-labelledby="media-h" data-testid="ws-media">
      <div className="card-head">
        <h2 id="media-h">Media library</h2>
      </div>
      <div className="toolbar">
        <div className="field">
          <label htmlFor={ids.k}>Kind</label>
          <select id={ids.k} className="select" data-testid="media-kind" value={kind} onChange={(e) => (setOffset(0), setKind(e.target.value))}>
            <option value="">All</option>
            {MEDIA_KINDS.map((k) => (
              <option key={k} value={k}>
                {humanize(k)}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={ids.b}>Brand</label>
          <select id={ids.b} className="select" data-testid="media-brand" value={brand} onChange={(e) => (setOffset(0), setBrand(e.target.value))}>
            {scope.brands.length > 1 ? <option value="">Every brand</option> : null}
            {scope.brands.map((b) => (
              <option key={b.brand_id} value={b.brand_id}>
                {b.name}
              </option>
            ))}
          </select>
        </div>
      </div>
      <SectionState state={media.state} retry={media.retry} what="Media library" contract="GET /sandbox/v1/clients/{tenant_id}/media" testId="media-state">
        {(d: MediaList) =>
          d.items.length === 0 ? (
            <EmptyState title="No media" testId="media-empty">
              {kind || brand ? "Nothing matches these filters." : "Rendered and provider media appear here after runs produce them."}
            </EmptyState>
          ) : (
            <>
              <ul className="media-grid" data-testid="media-grid" style={{ listStyle: "none", margin: 0 }}>
                {d.items.map((m) => (
                  <li key={m.sha256} className="media-tile" data-testid="media-tile" data-kind={m.kind ?? ""} data-sha={m.sha256}>
                    <Preview m={m} tenantId={tid} />
                    <div className="media-meta">
                      <div>
                        <strong>{m.kind ? humanize(m.kind) : NOT_REPORTED}</strong> {m.synthetic === true ? <span className="badge badge-neutral">test data</span> : null}
                      </div>
                      <div className="muted">
                        {reported(m.mime)} · {bytesText(m.bytes)}
                      </div>
                      <div className="muted">
                        {reported(m.brand_id)} · {m.source ? humanize(m.source) : NOT_REPORTED}
                      </div>
                      <div className="muted">
                        <code>{shortId(m.sha256, 12)}</code>
                        {m.run_id ? ` · run ${shortId(m.run_id)}` : ""}
                      </div>
                      <div className="muted">{m.created_at ? formatUtc(m.created_at) : NOT_REPORTED}</div>
                    </div>
                  </li>
                ))}
              </ul>
              <div className="card-foot">
                <Pager total={total(d.total, d.items.length)} limit={limit} offset={offset} onChange={setOffset} testId="media-pager" />
              </div>
            </>
          )
        }
      </SectionState>
    </section>
  );
}

// ---- notifications --------------------------------------------------------------------------------------------
/** Unread count for the tab badge (GET /notifications?unread=true&limit=1 → total); null = not reported. */
export function useUnreadCount(mode: ApiMode, tid: string | null) {
  const load = useCallback(() => (tid ? clientsApi.notifications(tid, { unread: true, limit: 1 }) : Promise.resolve(null)), [tid]);
  const s = useSandbox(mode, load);
  const t = s.state.data?.total;
  return { count: typeof t === "number" && Number.isFinite(t) ? t : null, refresh: s.refresh };
}

/** Notices about a step of a release (publishing/notices.py): the step is done under Publishing of that brand. */
const RELEASE_STEP = /^(release_(needs_review|needs_go|post_now|will_be_sent)|publication_needs_release)$/;

export function NotificationsTab({ mode, scope, onRead, onRelease }: { mode: ApiMode; scope: WorkspaceScope; onRead: () => void; onRelease?: (brandId: string) => void }) {
  const tid = scope.tenantId as string;
  const [unread, setUnread] = useState(false);
  const [offset, setOffset] = useState(0);
  const limit = 25;
  const load = useCallback(() => avail(clientsApi.notifications(tid, { unread, limit, offset })), [tid, unread, offset]);
  const list = useSandbox(mode, load);
  const act = useAction();
  return (
    <section className="card" aria-labelledby="ntf-h" data-testid="ws-notifications">
      <div className="card-head">
        <h2 id="ntf-h">Notifications</h2>
        <label className="check-row small">
          <input type="checkbox" data-testid="ntf-unread-only" checked={unread} onChange={(e) => (setOffset(0), setUnread(e.target.checked))} /> Unread only
        </label>
      </div>
      <SectionState state={list.state} retry={list.retry} what="Notifications" contract="GET /sandbox/v1/clients/{tenant_id}/notifications" testId="ntf-state">
        {(d: NotificationList) =>
          d.items.length === 0 ? (
            <EmptyState title={unread ? "No unread notifications" : "No notifications"} testId="ntf-empty" />
          ) : (
            <>
              <ul className="list" data-testid="ntf-list">
                {d.items.map((n) => {
                  const isUnread = !n.read_at;
                  return (
                    <li key={n.notification_id} className="list-row" data-testid="ntf-row" data-unread={isUnread ? "true" : "false"} data-severity={n.severity ?? ""}>
                      <div className="grow">
                        <div className="list-title">
                          {isUnread ? <span className="unread-dot" role="img" aria-label="unread" /> : null}
                          <span className={`badge ${n.severity === "critical" ? "badge-bad" : n.severity === "warning" ? "badge-warn" : "badge-info"}`}>{reported(n.severity)}</span> {reported(n.title)}
                        </div>
                        <div className="list-sub">
                          {n.detail ? `${n.detail} · ` : ""}
                          {n.kind ? humanize(n.kind) : NOT_REPORTED} · {n.subject_type ? `${n.subject_type} ${n.subject_id ?? ""}` : "no subject"}
                          {n.brand_id ? ` · ${n.brand_id}` : ""} · {n.created_at ? formatUtc(n.created_at) : NOT_REPORTED}
                          {n.read_at ? ` · read ${formatUtc(n.read_at)}` : ""}
                        </div>
                      </div>
                      {onRelease && n.brand_id && RELEASE_STEP.test(n.kind ?? "") ? (
                        <button type="button" className="btn btn-sm" data-testid="ntf-open-publishing" onClick={() => onRelease(n.brand_id as string)}>
                          Open Publishing
                        </button>
                      ) : n.kind === "publication_to_plan" && n.subject_type === "content" && n.subject_id ? (
                        <Link className="btn btn-sm" data-testid="ntf-open-piece" href={`/content/${encodeURIComponent(n.subject_id)}${scope.tenantParam ? `?tenant=${encodeURIComponent(scope.tenantParam)}` : ""}`}>
                          Open the piece
                        </Link>
                      ) : n.kind?.startsWith("topics.") && n.brand_id ? (
                        <Link className="btn btn-sm" data-testid="ntf-open-topics" href={n.subject_type === "automation" && n.subject_id ? automationHref(n.subject_id, scope.tenantParam, n.brand_id) : `/calendar?brand=${encodeURIComponent(n.brand_id)}`}>
                          Open the subjects
                        </Link>
                      ) : null}
                      {isUnread ? (
                        <button
                          type="button"
                          className="btn btn-sm"
                          data-testid="ntf-read"
                          disabled={act.busy}
                          onClick={() =>
                            void act
                              .run(async () => {
                                await clientsApi.markRead(tid, n.notification_id);
                                return "Marked as read.";
                              })
                              .then(() => {
                                list.refresh();
                                onRead();
                              })
                          }
                        >
                          Mark read
                        </button>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
              <div className="card-foot">
                <Pager total={total(d.total, d.items.length)} limit={limit} offset={offset} onChange={setOffset} testId="ntf-pager" />
              </div>
            </>
          )
        }
      </SectionState>
      <div className="card-body">
        <ActionStatus a={act} testId="ntf-action" />
      </div>
    </section>
  );
}

// ---- audit ------------------------------------------------------------------------------------------------------
export function AuditTab({ mode, scope }: { mode: ApiMode; scope: WorkspaceScope }) {
  const tid = scope.tenantId as string;
  const id = useId();
  const [action, setAction] = useState("");
  const [applied, setApplied] = useState("");
  const [offset, setOffset] = useState(0);
  const limit = 25;
  const load = useCallback(() => avail(clientsApi.audit(tid, { action: applied || undefined, limit, offset })), [tid, applied, offset]);
  const list = useSandbox(mode, load);
  return (
    <section className="card" aria-labelledby="aud-h" data-testid="ws-audit">
      <div className="card-head">
        <h2 id="aud-h">Audit history</h2>
      </div>
      <form
        className="toolbar"
        role="search"
        onSubmit={(e) => {
          e.preventDefault();
          setOffset(0);
          setApplied(action.trim());
        }}
      >
        <div className="field">
          <label htmlFor={`${id}-a`}>Action</label>
          <input id={`${id}-a`} className="input" data-testid="audit-action" value={action} maxLength={100} placeholder="e.g. account.created" onChange={(e) => setAction(e.target.value)} />
        </div>
        <button type="submit" className="btn" style={{ alignSelf: "end" }} data-testid="audit-apply">
          Filter
        </button>
      </form>
      <SectionState state={list.state} retry={list.retry} what="Audit history" contract="GET /sandbox/v1/clients/{tenant_id}/audit" testId="audit-state">
        {(d: AuditList) =>
          d.items.length === 0 ? (
            <EmptyState title="No audit events" testId="audit-empty" />
          ) : (
            <>
              <div className="table-wrap">
                <table data-testid="audit-table">
                  <thead>
                    <tr>
                      <th scope="col" className="num">
                        Seq
                      </th>
                      <th scope="col">Action</th>
                      <th scope="col">Actor</th>
                      <th scope="col">Subject</th>
                      <th scope="col">Brand</th>
                      <th scope="col">When</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.items.map((r) => (
                      <tr key={r.seq} data-testid="audit-history-row">
                        <td className="num">{r.seq}</td>
                        <td>
                          <code>{reported(r.action)}</code>
                        </td>
                        <td className="small">{reported(r.actor_id)}</td>
                        <td className="small">{r.subject_type ? `${r.subject_type} ${r.subject_id ?? ""}` : NOT_REPORTED}</td>
                        <td className="small">{r.brand_id ?? "—"}</td>
                        <td className="small">{r.created_at ? formatUtc(r.created_at) : NOT_REPORTED}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="card-foot">
                <Pager total={total(d.total, d.items.length)} limit={limit} offset={offset} onChange={setOffset} testId="audit-pager" />
              </div>
            </>
          )
        }
      </SectionState>
      <div className="card-body">
        <p className="small muted">The audit trail is complete: nobody can change or remove an entry.</p>
      </div>
    </section>
  );
}

// ---- analytics --------------------------------------------------------------------------------------------------

function num(v: number | null | undefined): string {
  return typeof v === "number" && Number.isFinite(v) ? formatInt(v) : NOT_REPORTED;
}

function Cells({ c, testId }: { c: AnalyticsCounts | null | undefined; testId: string }) {
  return (
    <>
      <td className="num" data-testid={`${testId}-runs`}>
        {num(c?.runs?.total)}
      </td>
      <td className="num">{num(c?.runs?.succeeded)}</td>
      <td className="num" data-testid={`${testId}-failed`}>
        {num(c?.runs?.failed)}
      </td>
      <td className="num">{num(c?.runs?.held)}</td>
      <td className="num" data-testid={`${testId}-packages`}>
        {num(c?.content_packages)}
      </td>
      <td className="num">{num(c?.approvals_pending)}</td>
      <td className="num">{num(c?.provider_requests?.mock)}</td>
      <td className="num" data-testid={`${testId}-real`}>
        {num(c?.provider_requests?.real)}
      </td>
    </>
  );
}

export function AnalyticsTab({ mode, scope }: { mode: ApiMode; scope: WorkspaceScope }) {
  const tid = scope.tenantId as string;
  const id = useId();
  const [month, setMonth] = useState("");
  const [applied, setApplied] = useState("");
  const load = useCallback(() => avail(clientsApi.analytics(tid, applied || null)), [tid, applied]);
  const a = useSandbox(mode, load);
  const names = new Map((scope.client.state.data?.brands ?? []).map((b) => [b.brand_id, b.name]));
  return (
    <div className="stack" data-testid="ws-analytics">
      <form
        className="toolbar card"
        onSubmit={(e) => {
          e.preventDefault();
          if (monthValid(month)) setApplied(month);
        }}
      >
        <div className="field">
          <label htmlFor={`${id}-m`}>Month (YYYY-MM, blank = current)</label>
          <input id={`${id}-m`} className="input" data-testid="analytics-month" value={month} maxLength={7} placeholder="2026-12" aria-invalid={!monthValid(month)} onChange={(e) => setMonth(e.target.value.trim())} />
        </div>
        <button type="submit" className="btn" style={{ alignSelf: "end" }} disabled={!monthValid(month)} data-testid="analytics-apply">
          Show
        </button>
        {!monthValid(month) ? <span className="small muted">Use YYYY-MM.</span> : null}
        <ExportButton tid={tid} what="figures" brandId={null} month={applied || null} label="Download the figures" />
        <ExportButton tid={tid} what="content" brandId={null} month={applied || null} label="Download the content list" />
      </form>
      <SectionState state={a.state} retry={a.retry} what="Client analytics" contract="GET /sandbox/v1/clients/{tenant_id}/analytics?month" testId="analytics-state">
        {(d: ClientAnalytics) => {
          const t = d.totals ?? null;
          const brands = Array.isArray(d.brands) ? d.brands : null;
          return (
            <>
              <section className="grid grid-kpi" aria-label={`Totals for ${d.month ?? "the month"}`} data-testid="analytics-kpis">
                <KpiCard testId="an-kpi-runs" label="Runs" icon="activity" value={num(t?.runs?.total)} note={`${num(t?.runs?.failed)} failed · ${num(t?.runs?.held)} held`} />
                <KpiCard testId="an-kpi-packages" label="Content packages" icon="layers" value={num(t?.content_packages)} />
                <KpiCard testId="an-kpi-approvals" label="Approvals pending" icon="approvals" tone="amber" value={num(t?.approvals_pending)} />
                <KpiCard testId="an-kpi-provider" label="Provider requests" icon="plug" value={num(t?.provider_requests?.mock)} unit="mock" note={`${num(t?.provider_requests?.real)} real`} />
              </section>
              <section className="card" aria-labelledby="an-h">
                <div className="card-head">
                  <h2 id="an-h">By brand · {reported(d.month)}</h2>
                </div>
                {brands === null ? (
                  <p className="card-body muted" data-testid="analytics-brands-missing">
                    Per-brand figures not reported.
                  </p>
                ) : brands.length === 0 ? (
                  <EmptyState title="No brand activity this month" testId="analytics-empty" />
                ) : (
                  <div className="table-wrap">
                    <table data-testid="analytics-table">
                      <thead>
                        <tr>
                          <th scope="col">Brand</th>
                          <th scope="col" className="num">Runs</th>
                          <th scope="col" className="num">Succeeded</th>
                          <th scope="col" className="num">Failed</th>
                          <th scope="col" className="num">Held</th>
                          <th scope="col" className="num">Packages</th>
                          <th scope="col" className="num">Approvals pending</th>
                          <th scope="col" className="num">Simulated requests</th>
                          <th scope="col" className="num">Real requests</th>
                        </tr>
                      </thead>
                      <tbody>
                        {brands.map((b) => (
                          <tr key={b.brand_id} data-testid="analytics-row" data-brand={b.brand_id}>
                            <td>
                              {names.get(b.brand_id) ?? b.brand_id}
                              <div className="cell-sub">
                                <code>{b.brand_id}</code>
                              </div>
                            </td>
                            <Cells c={b} testId={`an-${b.brand_id}`} />
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
                <div className="card-foot">A value that was not reported is shown as “not reported”, never as 0. {countText(brands?.length)} brand(s).</div>
              </section>
            </>
          );
        }}
      </SectionState>
    </div>
  );
}
