"use client";

/**
 * The start page ("/") of every sign-in (Mission 45, on the two portals of Mission 41, OP-02): the owner's overview, the
 * platform team's work of today, and the client's own start page. Which one it is comes from the server's summary of the
 * signed-in person. Offline, or with a service that does not name a portal, the page of the demonstration stays.
 */
import type { ApiMode } from "../../lib/mode";
import { viewOf } from "../../lib/areas";
import { ClientHome } from "../m45/ClientHome";
import { CommandHome } from "../m45/CommandHome";
import { useShellStatus } from "../shell/ShellStatus";
import { LoadingState } from "../ui/primitives";
import { DashboardView } from "../views/DashboardView";

export function HomeView({ mode }: { mode: ApiMode }) {
  if (mode !== "connected-sandbox") return <DashboardView mode={mode} />;
  return <ConnectedHome />;
}

function ConnectedHome() {
  const { portal } = useShellStatus();
  if (portal.status === "loading" || portal.status === "idle") return <LoadingState label="Loading your overview…" kpis={3} rows={2} />;
  const me = portal.status === "ok" ? portal.data : null;
  const view = viewOf(me);
  if (!me || !view) return <DashboardView mode="connected-sandbox" />;
  return view === "client" ? <ClientHome me={me} /> : <CommandHome view={view} admin={me.platform_role === "platform_admin"} />;
}
