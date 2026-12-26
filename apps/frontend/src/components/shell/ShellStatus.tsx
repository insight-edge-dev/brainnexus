"use client";

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import type { ContextResponse, HealthResponse, PortalMe } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { setClientAudience } from "../../lib/audience";
import { authApi, type SessionResult } from "../../lib/auth-client";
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
  /** The menu on a narrow screen, where it opens over the page (Mission 45). */
  menuOpen: boolean;
  setMenuOpen: (open: boolean) => void;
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
  const [again, contextAgain, portalAgain] = [auth.refresh, context.refresh, portal.refresh];
  // another person or client: the top bar, the scope and the portal change with the session
  const refreshAuth = useCallback(() => {
    again();
    contextAgain();
    portalAgain();
  }, [again, contextAgain, portalAgain]);
  const isClient = portal.state.status === "ok" && portal.state.data?.portal === "client";
  useEffect(() => setClientAudience(isClient), [isClient]);
  useEffect(() => {
    if (mode !== "connected-sandbox") return;
    const t = window.setInterval(refresh, POLL_MS);
    return () => window.clearInterval(t);
  }, [mode, refresh]);
  return (
    <Ctx.Provider value={{ mode, dev, health: health.state, context: context.state, auth: auth.state, refreshAuth, portal: portal.state, menuOpen, setMenuOpen }}>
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
  if (h.status === "error") return { tone: "bad", label: "Service not reachable" };
  if (h.status !== "ok" || !h.data) return { tone: "idle", label: "Checking…" };
  return h.data.status === "ok" ? { tone: "ok", label: "All services work" } : { tone: "warn", label: "Partly working" };
}
