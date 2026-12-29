"use client";

import { usePathname } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, useSyncExternalStore, type ReactNode } from "react";
import type { ContextResponse, HealthResponse, PortalMe } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { setClientAudience } from "../../lib/audience";
import { authApi, type SessionResult } from "../../lib/auth-client";
import { healthApi, type WatchdogStateOut } from "../../lib/health-client";
import { forgetWho, keepWho, keptWho } from "../../lib/kept";
import { OUTSIDE_PAGES } from "../../lib/nav";
import type { Optional } from "../../lib/optional";
import { rolesText } from "../../lib/role-names";
import { sessionDisplayName } from "../../lib/session-reader";
import { incidentsText, onlyToClose } from "../../lib/watchdog-words";
import { contentApi } from "../../lib/content-client";
import { sandboxApi } from "../../lib/sandbox-client";
import { useSandbox, type SandboxState } from "../../lib/use-sandbox";

/**
 * Shell-level status (topbar + sidebar): backend health and operator context.
 * Connected Sandbox Mode only; Offline Demo Mode makes no backend calls at all.
 */
interface ShellStatusValue {
  mode: ApiMode;
  /** Mission 45: a development computer, not a server (lib/dev-principal.sessionOnly); decides only what the menu offers. */
  dev: boolean;
  health: SandboxState<HealthResponse>;
  context: SandboxState<ContextResponse>;
  /** Browser sign-in session (GET /auth/v1/session via the /api/auth BFF); idle in Offline Demo Mode. */
  auth: SandboxState<SessionResult>;
  refreshAuth: () => void;
  /** Mission 41 lane A: which portal this principal uses (GET /sandbox/v1/portal/me); UX only, never authorization. */
  portal: SandboxState<PortalMe>;
  /** What the independent watchdog reports; null for a client's people, who are not told about the installation. */
  watch: SandboxState<Watch>;
  /** The menu on a narrow screen, where it opens over the page (Mission 45). */
  menuOpen: boolean;
  /** Only for drawing the header and the menu, never to decide what a page shows: whose they are, and whether that is still open. */
  shown: Shown;
  setMenuOpen: (open: boolean) => void;
}

type Who = { name: string; role: string; portal: Pick<PortalMe, "portal" | "platform_role" | "client_role" | "look"> };
/** `nobody`: a page for people without a session, and there is none. `who` may come from the page before until the server has answered. */
export interface Shown { nobody: boolean; waiting: boolean; who: Who | null; portal: Who["portal"] | null }

export type Watch = Optional<WatchdogStateOut> | null;
const notAsked = async (): Promise<Watch> => null;

const never = () => () => undefined;
function readWho(raw: string | null): Who | null {
  try {
    const v = JSON.parse(raw ?? "null") as Partial<Who> | null;
    return v && typeof v.name === "string" && typeof v.role === "string" && v.portal ? (v as Who) : null;
  } catch {
    return null;
  }
}

const Ctx = createContext<ShellStatusValue | null>(null);
const POLL_MS = 30_000;

export function ShellStatusProvider({ mode, dev, children }: { mode: ApiMode; dev: boolean; children: ReactNode }) {
  const health = useSandbox<HealthResponse>(mode, sandboxApi.systemHealth);
  const context = useSandbox<ContextResponse>(mode, sandboxApi.context);
  const auth = useSandbox<SessionResult>(mode, authApi.session);
  const portal = useSandbox<PortalMe>(mode, contentApi.portalMe);
  const [menuOpen, setMenuOpen] = useState(false);
  const { refresh } = health;
  const team = portal.state.status === "ok" && portal.state.data?.portal === "super_admin";
  const watch = useSandbox<Watch>(mode, team ? healthApi.watchdog : notAsked);
  const { refresh: watchAgain } = watch;
  const [again, contextAgain, portalAgain] = [auth.refresh, context.refresh, portal.refresh];
  // another person or client: the top bar, the scope and the portal change with the session. The services are asked again too:
  // before the sign-in they answered "sign in first", and that stayed on screen until the next round of the clock
  const refreshAuth = useCallback(() => {
    again();
    contextAgain();
    portalAgain();
    refresh();
  }, [again, contextAgain, portalAgain, refresh]);
  const isClient = portal.state.status === "ok" && portal.state.data?.portal === "client";
  useEffect(() => setClientAudience(isClient), [isClient]);
  useEffect(() => {
    if (mode !== "connected-sandbox") return;
    const t = window.setInterval(() => (refresh(), watchAgain()), POLL_MS);
    return () => window.clearInterval(t);
  }, [mode, refresh, watchAgain]);
  const pathname = usePathname() ?? "/";
  const session = auth.state.status === "ok" && auth.state.data?.state === "SIGNED_IN" ? auth.state.data.session : null;
  const asking = (s: { status: string }) => s.status === "loading" || s.status === "idle";
  const me = portal.state.status === "ok" ? portal.state.data : null;
  useEffect(() => {
    if (session && me) keepWho({ name: sessionDisplayName(session), role: rolesText(session.roles), portal: { portal: me.portal, platform_role: me.platform_role, client_role: me.client_role, look: me.look } });
    else if (!asking(auth.state) && !session) forgetWho();
  }, [session, me, auth.state]);
  const kept = useSyncExternalStore(never, keptWho, () => null);
  const shown = useMemo<Shown>(() => {
    const nobody = mode === "connected-sandbox" && !!OUTSIDE_PAGES[pathname] && !session;
    const before = mode === "connected-sandbox" && !nobody && (asking(auth.state) || session) ? readWho(kept) : null;
    const waiting = mode === "connected-sandbox" && !nobody && asking(portal.state);
    return { nobody, who: before, portal: nobody ? null : me ?? (waiting ? before?.portal ?? null : null), waiting: waiting && !before };
  }, [mode, pathname, session, me, kept, auth.state, portal.state]);
  return (
    <Ctx.Provider value={{ shown, mode, dev, health: health.state, context: context.state, auth: auth.state, refreshAuth, portal: portal.state, watch: watch.state, menuOpen, setMenuOpen }}>
      {children}
    </Ctx.Provider>
  );
}

export function useShellStatus(): ShellStatusValue {
  const v = useContext(Ctx);
  if (!v) throw new Error("useShellStatus must be used inside ShellStatusProvider");
  return v;
}

export type Tone = "ok" | "warn" | "bad" | "idle";

/** Overall connection/health summary derived only from the real health response. */
export function summarizeHealth(mode: ApiMode, h: SandboxState<HealthResponse>): { tone: Tone; label: string } {
  if (mode === "offline-demo") return { tone: "idle", label: "System not connected" };
  if (h.status === "error" && h.error?.status === 401) return { tone: "idle", label: "Not signed in" }; // it answered
  if (h.status === "error") return { tone: "bad", label: "Service not reachable" };
  if (h.status !== "ok" || !h.data) return { tone: "idle", label: "Checking…" };
  return h.data.status === "ok" ? { tone: "ok", label: "Services answer" } : { tone: "warn", label: "Partly working" };
}

/**
 * The one state of the whole system: the worst that is known. "All services work" needs a watchdog that is awake and
 * reports nothing; without one the element says so and is never green for the platform's team.
 */
export function wholeState(mode: ApiMode, h: SandboxState<HealthResponse>, team: boolean, watch: SandboxState<Watch>, safetyDiffers = false): { tone: Tone; label: string } {
  const services = summarizeHealth(mode, h);
  if (services.tone === "bad") return services;
  if (safetyDiffers) return { tone: "bad", label: "Safety setting differs" };
  if (!team || mode === "offline-demo") return services;
  const w = watch.data?.available && watch.data.data.status === "OK" ? watch.data.data : null;
  if (w?.open_incidents?.length) return { tone: onlyToClose(w.open_incidents) ? "warn" : "bad", label: incidentsText(w.open_incidents) };
  if (services.tone !== "ok") return services;
  if (watch.status === "loading") return { tone: "idle", label: "Checking…" };
  return w ? { tone: "ok", label: "All services work" } : { tone: "idle", label: "Services answer, not watched" };
}
