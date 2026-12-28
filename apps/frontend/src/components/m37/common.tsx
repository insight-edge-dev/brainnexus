"use client";

/**
 * Shared pieces for the Mission 37 multi-client pages (Platform, Workspace, Automation Studio). PROPOSED beyond RC4;
 * sandbox, pre-T00. These pages only ever talk to the backend through the BFF: Offline Demo Mode shows that they need
 * Connected Sandbox Mode instead of sample data, so nothing here can be mistaken for backend output.
 */
import { useCallback, useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import { useSearchParams } from "next/navigation";
import type { ContextResponse } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { clientsApi, explainError, platformApi, type ClientOut } from "../../lib/multiclient-client";
import { setOpenBrand } from "../../lib/open-brand";
import { sandboxApi } from "../../lib/sandbox-client";
import { useSandbox } from "../../lib/use-sandbox";
import { Icon } from "../ui/Icon";
import { SupportDetails } from "../ui/SupportDetails";
import { EmptyState, Notice } from "../ui/primitives";
import { useModal } from "../../lib/use-modal";

const ZONES: string[] = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : [];

/** The time zones a browser knows, offered while somebody types one. */
export function TimeZones({ id }: { id: string }) {
  return <datalist id={id}>{ZONES.map((z) => <option key={z} value={z} />)}</datalist>;
}

export function ConnectedOnly({ what }: { what: string }) {
  return (
    <div className="notice warn" data-testid="connected-only" data-state="OFFLINE">
      <Icon name="ban" size={16} />
      <div>
        <strong>{what} needs connected mode.</strong> This page works with stored records. The offline demonstration has none, and nothing is shown in their place.
      </div>
    </div>
  );
}

/** A refused or failed action: the backend code, its message and a plain-language hint. */
export function ActionError({ error, testId = "action-error" }: { error: unknown; testId?: string }) {
  const e = explainError(error);
  return (
    <div className="notice bad" role="alert" data-testid={testId} data-code={e.code}>
      <Icon name="alert" size={16} />
      <div>
        <strong>{e.hint ?? "The system refused the request."}</strong> {e.message}
        <SupportDetails error={{ error_code: e.code, correlation_id: e.correlationId }} />
      </div>
    </div>
  );
}

/** One in-flight action at a time per panel: busy flag, last success line, last error. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const run = useCallback(async (fn: () => Promise<string | null | void>): Promise<boolean> => {
    setBusy(true);
    setDone(null);
    setError(null);
    try {
      const msg = await fn();
      if (msg) setDone(msg);
      return true;
    } catch (e) {
      setError(e);
      return false;
    } finally {
      setBusy(false);
    }
  }, []);
  const reset = useCallback(() => {
    setDone(null);
    setError(null);
  }, []);
  return { busy, done, error, run, reset };
}

export type Action = ReturnType<typeof useAction>;

export function ActionStatus({ a, testId = "action" }: { a: { done: string | null; error: unknown }; testId?: string }) {
  return (
    <>
      {a.done ? (
        <div role="status" data-testid={`${testId}-done`}>
          <Notice tone="ok">{a.done}</Notice>
        </div>
      ) : null}
      {a.error ? <ActionError error={a.error} testId={`${testId}-error`} /> : null}
    </>
  );
}

/**
 * The consistent confirmation dialog for consequential actions (lifecycle, status, cancel, approve). A reason is
 * required (min 3 characters, the backend minimum) and is sent to the backend with the action.
 */
export function ReasonDialog({
  title,
  children,
  confirmLabel,
  tone = "primary",
  busy,
  reasonLabel = "Reason (recorded in the audit trail)",
  minLength = 3,
  onConfirm,
  onCancel,
  confirmDisabled = false,
  testId = "reason-dialog",
}: {
  title: string;
  children?: ReactNode;
  confirmLabel: string;
  tone?: "primary" | "success" | "danger";
  busy?: boolean;
  reasonLabel?: string;
  minLength?: number;
  onConfirm: (reason: string) => void;
  onCancel: () => void;
  /** Mission 39: extra form fields in `children` may block confirming (Cancel stays available). */
  confirmDisabled?: boolean;
  testId?: string;
}) {
  const id = useId();
  const ref = useRef<HTMLDialogElement>(null);
  const [reason, setReason] = useState("");
  const short = reason.trim().length < minLength;
  useModal(ref);
  return (
    <dialog
      ref={ref}
      className="modal"
      aria-labelledby={`${id}-title`}
      data-testid={testId}
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) onCancel();
      }}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!busy && !short && !confirmDisabled) onConfirm(reason.trim());
        }}
      >
        <div className="modal-head">
          <h2 id={`${id}-title`}>{title}</h2>
        </div>
        <div className="modal-body stack">
          {children}
          <div className="field">
            <label htmlFor={`${id}-reason`}>{reasonLabel}</label>
            <textarea
              id={`${id}-reason`}
              className="textarea"
              data-testid={`${testId}-reason`}
              value={reason}
              maxLength={500}
              required
              autoFocus
              aria-describedby={`${id}-hint`}
              onChange={(e) => setReason(e.target.value)}
            />
            <span id={`${id}-hint`} className="field-hint">
              Required, {minLength}–500 characters.
            </span>
          </div>
        </div>
        <div className="modal-foot">
          <button type="button" className="btn" onClick={onCancel} disabled={busy} data-testid={`${testId}-cancel`}>
            Cancel
          </button>
          <button type="submit" className={`btn btn-${tone}`} disabled={busy || short || confirmDisabled} data-testid={`${testId}-submit`}>
            {busy ? "Working…" : confirmLabel}
          </button>
        </div>
      </form>
    </dialog>
  );
}

export function Pager({ total, limit, offset, onChange, testId = "pager" }: { total: number; limit: number; offset: number; onChange: (offset: number) => void; testId?: string }) {
  const from = total === 0 ? 0 : offset + 1;
  const to = Math.min(offset + limit, total);
  return (
    <div className="row" data-testid={testId} style={{ justifyContent: "space-between", gap: "0.5rem" }}>
      <span className="small muted" data-testid={`${testId}-range`}>
        {from}–{to} of {total}
      </span>
      <span className="btn-row">
        <button type="button" className="btn btn-sm" disabled={offset <= 0} onClick={() => onChange(Math.max(0, offset - limit))} data-testid={`${testId}-prev`}>
          Previous
        </button>
        <button type="button" className="btn btn-sm" disabled={offset + limit >= total} onClick={() => onChange(offset + limit)} data-testid={`${testId}-next`}>
          Next
        </button>
      </span>
    </div>
  );
}

/** A disabled control's role reason (display only; the backend authorizes every request). */
export function RoleNote({ reason, testId }: { reason: string | null; testId?: string }) {
  if (!reason) return null;
  return (
    <p className="small muted" data-testid={testId ?? "role-note"}>
      <Icon name="lock" size={13} /> {reason}
    </p>
  );
}

// ---- workspace scope ---------------------------------------------------------------------------------------------
export interface ScopeOption {
  tenant_id: string;
  /** null = tenant-wide membership (all brands of the client). */
  brand_id: string | null;
  label: string;
}

const STORE = "bn_m37_scope";
/** Every useWorkspaceScope on the page follows a selection made in any of them (Mission 42). */
const SCOPE_EVENT = "bn:workspace-scope";

/**
 * A client's display label from a possibly narrowed admin list row (Mission 38: the platform list may expose only the
 * admin-required fields): display name, then name, then the id.
 */
export function clientLabel(c: { tenant_id: string; display_name?: string | null; name?: string | null }): string {
  return c.display_name || c.name || c.tenant_id;
}

export function isPlatformAdmin(ctx: ContextResponse | null): boolean {
  return !!ctx && ctx.roles.includes("platform_admin") && ctx.scopes.some((s) => s.brand_id === null);
}

/**
 * The organization/brand switcher state. Options are only the memberships this principal holds (GET /context
 * scopes); a platform administrator may also address the clients the platform list returns. The selected client's
 * brands come from GET /clients/{tenant_id}; a brand-scoped membership only ever offers its own brand. The backend
 * re-checks scope on every request (SCOPE_DENIED), so a stale selection can never widen access.
 */
export function useWorkspaceScope(mode: ApiMode) {
  const ctx = useSandbox<ContextResponse>(mode, sandboxApi.context);
  const admin = isPlatformAdmin(ctx.state.data);
  const loadClients = useCallback(() => (admin ? platformApi.clients({ limit: 100 }) : Promise.resolve(null)), [admin]);
  const adminClients = useSandbox(mode, loadClients);
  // Read once on mount (client only); nothing renders from it before the context has loaded, so SSR output matches.
  // A link that names a client (`?tenant=…&brand=…`) opens the page on it; the backend still decides what may be read.
  const asked = useSearchParams();
  const [chosen, setChosen] = useState<{ tenant_id: string; brand_id: string | null } | null>(() => {
    const t = asked?.get("tenant");
    if (t) return { tenant_id: t, brand_id: asked?.get("brand") ?? null };
    if (typeof window === "undefined") return null;
    try {
      const raw = window.sessionStorage.getItem(STORE);
      if (!raw) return null;
      const o = JSON.parse(raw) as { tenant_id?: unknown; brand_id?: unknown };
      return typeof o.tenant_id === "string" ? { tenant_id: o.tenant_id, brand_id: typeof o.brand_id === "string" ? o.brand_id : null } : null;
    } catch {
      return null;
    }
  });

  const options: ScopeOption[] = useMemo(() => {
    const out: ScopeOption[] = [];
    const seen = new Set<string>();
    for (const s of ctx.state.data?.scopes ?? []) {
      const k = `${s.tenant_id}|${s.brand_id ?? ""}`;
      if (seen.has(k)) continue;
      seen.add(k);
      out.push({ tenant_id: s.tenant_id, brand_id: s.brand_id, label: s.brand_id ? `${s.tenant_id} · ${s.brand_id}` : s.tenant_id });
    }
    for (const c of adminClients.state.data?.items ?? []) {
      const k = `${c.tenant_id}|`;
      if (seen.has(k)) continue;
      seen.add(k);
      out.push({ tenant_id: c.tenant_id, brand_id: null, label: clientLabel(c) });
    }
    return out;
  }, [ctx.state.data, adminClients.state.data]);

  const membership = options.find((o) => o.tenant_id === chosen?.tenant_id) ?? options[0] ?? null;
  const tenantId = membership?.tenant_id ?? null;
  const loadClient = useCallback(() => (tenantId ? clientsApi.get(tenantId) : Promise.resolve(null as ClientOut | null)), [tenantId]);
  const client = useSandbox(mode, loadClient);
  const allowedBrands = (client.state.data?.brands ?? []).filter((b) => {
    const pinned = options.filter((o) => o.tenant_id === tenantId).map((o) => o.brand_id);
    return pinned.includes(null) || pinned.includes(b.brand_id);
  });
  const brandId = allowedBrands.find((b) => b.brand_id === chosen?.brand_id)?.brand_id ?? allowedBrands[0]?.brand_id ?? null;
  // Mission 45: requests that name no brand say which one is open here (a person may hold different roles per brand)
  useEffect(() => setOpenBrand(brandId), [brandId]);
  /** Only a platform administrator addressing another client names it; everyone else is pinned by the backend. */
  const tenantParam = admin && tenantId && !(ctx.state.data?.scopes ?? []).some((s) => s.tenant_id === tenantId) ? tenantId : null;

  useEffect(() => {
    const follow = (e: Event) => setChosen((e as CustomEvent<{ tenant_id: string; brand_id: string | null }>).detail);
    window.addEventListener(SCOPE_EVENT, follow);
    return () => window.removeEventListener(SCOPE_EVENT, follow);
  }, []);
  const select = useCallback((t: string, b: string | null) => {
    window.dispatchEvent(new CustomEvent(SCOPE_EVENT, { detail: { tenant_id: t, brand_id: b } }));
    const u = new URL(window.location.href);
    if (admin || u.searchParams.has("tenant")) {  // a reload keeps the choice, not the client the link named
      u.searchParams.set("tenant", t);
      if (b) u.searchParams.set("brand", b);
      else u.searchParams.delete("brand");
      window.history.replaceState(null, "", u);
    }
    try {
      window.sessionStorage.setItem(STORE, JSON.stringify({ tenant_id: t, brand_id: b }));
    } catch {
      /* ignore */
    }
  }, [admin]);
  /** The memberships are known: before that, tenantParam is not final (an admin's client list is still loading). */
  const settled = ctx.state.status === "ok" && (!admin || adminClients.state.status === "ok" || adminClients.state.status === "error");
  const clientsError = admin ? adminClients.state.error : null;
  /** An administrator of the platform who has not chosen a client (their own organization has no brand): nothing to ask for yet. */
  const unchosen = admin && !tenantParam && !brandId;
  const ready = settled && !unchosen;
  const choose = settled && unchosen && client.state.status !== "loading";
  return { ctx, admin, settled, ready, choose, clientsError, options, tenantId, tenantParam, client, brands: allowedBrands, brandId, select, roles: ctx.state.data?.roles ?? null, property: ctx.state.data?.limited_to_property ?? null, actorId: ctx.state.data?.actor_id ?? null };
}

/** Selects a client for the workspace pages from outside them (a client's own page linking to its workspace). */
export function rememberScope(tenantId: string, brandId: string | null = null): void {
  try {
    window.sessionStorage.setItem(STORE, JSON.stringify({ tenant_id: tenantId, brand_id: brandId }));
  } catch {
    /* ignore: the workspace then opens on the first membership, with its selector */
  }
}

export type WorkspaceScope = ReturnType<typeof useWorkspaceScope>;

/** Before an administrator of the platform has chosen: the page says so instead of showing nothing as "empty". */
export function ChooseClient({ children, testId = "choose-client" }: { children?: ReactNode; testId?: string }) {
  return (
    <EmptyState icon="users" title="Choose a client above" testId={testId}>
      {children ?? "Your choice stays while you go from page to page."}
    </EmptyState>
  );
}

/** `clientOnly`: the page below has its own chooser for the brands of the own organization. */
export function ScopeBar({ scope, testId = "scope-bar", clientOnly = false }: { scope: WorkspaceScope; testId?: string; clientOnly?: boolean }) {
  const ids = { t: useId(), b: useId() };
  // Mission 42: "No membership" / "No brand" are claims about loaded data, never shown while it is loading or failed.
  const ctxStatus = scope.ctx.state.status;
  const noTenant = ctxStatus === "ok" ? "No membership" : ctxStatus === "error" ? "Not available" : "Loading…";
  const clientStatus = scope.client.state.status;
  // While the operator's own organization has no brand, it stands for "no client chosen yet" for an administrator.
  const own = (o: ScopeOption) => scope.admin && scope.options.length > 1 && scope.ctx.state.data?.scopes.some((s) => s.tenant_id === o.tenant_id);
  const noBrand = ctxStatus === "ok" && !scope.tenantId ? "No brand" : clientStatus === "error" ? "Not available" : scope.client.state.data ? "No brand" : "Loading…";
  // Mission 45: with one organization and one brand there is nothing to choose, so nothing looks like a choice
  const known = !scope.admin && ctxStatus === "ok" && !!scope.client.state.data;
  const oneTenant = known && scope.options.length === 1, oneBrand = known && scope.brands.length === 1;
  if (oneTenant && oneBrand) return <p className="scope-one small muted" data-testid={testId}>Brand <strong>{scope.brands[0].name}</strong></p>;
  return (
    <div className="toolbar" data-testid={testId} role="group" aria-label="Organization and brand">
      {oneTenant ? null : (
      <div className="field">
        <label htmlFor={ids.t}>{scope.admin ? "Client" : "Organization"}</label>
        <select
          id={ids.t}
          className="select"
          data-testid={`${testId}-tenant`}
          value={scope.tenantId ?? ""}
          disabled={scope.options.length < 2}
          onChange={(e) => scope.select(e.target.value, null)}
        >
          {scope.options.length === 0 ? <option value="">{noTenant}</option> : null}
          {scope.options.map((o) => (
            <option key={`${o.tenant_id}|${o.brand_id ?? ""}`} value={o.tenant_id}>
              {!own(o) ? o.label : o.tenant_id === scope.tenantId && scope.brands.length ? "The platform's own organization" : "Choose a client…"}
            </option>
          ))}
        </select>
      </div>
      )}
      {clientOnly ? null : (
      <div className="field">
        <label htmlFor={ids.b}>Brand</label>
        <select
          id={ids.b}
          className="select"
          data-testid={`${testId}-brand`}
          value={scope.brandId ?? ""}
          disabled={scope.brands.length < 2}
          onChange={(e) => scope.tenantId && scope.select(scope.tenantId, e.target.value)}
        >
          {scope.brands.length === 0 ? <option value="">{noBrand}</option> : null}
          {scope.brands.map((b) => (
            <option key={b.brand_id} value={b.brand_id}>
              {b.name}
            </option>
          ))}
        </select>
      </div>
      )}
      {scope.admin ? (
        <p className="small muted" style={{ alignSelf: "end", margin: 0 }}>
          Each look into a client is recorded.
        </p>
      ) : null}
    </div>
  );
}

/**
 * Mission 42: a record addressed by its id that the selected client does not hold answers 404. A platform
 * administrator can be looking at the wrong client, so the page offers the client selector next to "Not found".
 */
export function ScopeOnNotFound({ scope, error }: { scope: WorkspaceScope; error: { status: number } | null }) {
  if (!scope.admin || error?.status !== 404) return null;
  return (
    <section className="card" aria-label="Choose another client" data-testid="not-found-scope">
      <div className="card-body">
        <p className="small" style={{ margin: 0 }}>
          This record is looked up in the client selected here. If it belongs to another client, select that client.
        </p>
      </div>
      <ScopeBar scope={scope} testId="not-found-scope-bar" />
    </section>
  );
}
