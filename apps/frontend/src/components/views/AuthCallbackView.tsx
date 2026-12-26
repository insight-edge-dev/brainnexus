"use client";

/**
 * /auth/callback: the allowlisted redirect URI for lane E OIDC sign-in. Reads `code` and `state` from the query
 * once and POSTs them through the BFF (/api/auth/callback). The session arrives only as an HttpOnly cookie; this
 * page never stores or displays a token or the code. In this build the backend always refuses (no verifier).
 */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import { SandboxApiError } from "../../lib/sandbox-client";
import { authApi } from "../../lib/auth-client";
import { errText } from "../forms/shared";
import { SyntheticLabel } from "../SyntheticLabel";
import { Notice, PageHeader } from "../ui/primitives";
import { LOGIN_BUILD_NOTE } from "./SessionView";
import { takeAsked, takeNext } from "../../lib/sign-in-link";
import { sessionDisplayName } from "../../lib/session-reader";
import { useShellStatus } from "../shell/ShellStatus";

type State = { kind: "idle" | "working" } | { kind: "done"; actor: string } | { kind: "error"; message: string };

export function AuthCallbackView({ mode }: { mode: ApiMode }) {
  const offline = mode === "offline-demo";
  const [state, setState] = useState<State>({ kind: "idle" });
  const ran = useRef(false);
  const router = useRouter();
  const { refreshAuth } = useShellStatus();
  useEffect(() => {
    if (offline || ran.current) return;
    ran.current = true;
    const q = new URLSearchParams(window.location.search);
    const asked = takeAsked();
    const code = q.get("code");
    const st = q.get("state");
    // Drop code/state from the address bar and history before anything else.
    window.history.replaceState(null, "", window.location.pathname);
    if (!code || !st) {
      queueMicrotask(() => setState({ kind: "error", message: "The identity provider did not return a code and state." }));
      return;
    }
    queueMicrotask(() => setState({ kind: "working" }));
    authApi.callback({ code, state: st, redirect_uri: `${window.location.origin}/auth/callback` }).then(
      (s) => {
        setState({ kind: "done", actor: sessionDisplayName(s) });
        refreshAuth();
        const next = takeNext();
        if (next) router.replace(next);
      },
      (e: unknown) =>
        setState({
          kind: "error",
          message: `${errText(e)}${asked && e instanceof SandboxApiError && e.status === 403 ? ` This person is not a member of ${asked}, the client this sign-in asked for.` : ""}`,
        }),
    );
  }, [offline, refreshAuth, router]);
  return (
    <>
      <PageHeader eyebrow="Administration · Access" title="Completing sign-in" subtitle="Exchanging the identity provider response for a server-side session." />
      <div className="stack" data-testid="auth-callback" data-state={offline ? "OFFLINE" : state.kind}>
        {offline ? (
          <Notice tone="warn">Offline Demo Mode: there is no backend, so sign-in cannot complete here. <SyntheticLabel /></Notice>
        ) : state.kind === "done" ? (
          <Notice tone="ok">Signed in as {state.actor}. Roles are display only; the backend decides every authorization.</Notice>
        ) : state.kind === "error" ? (
          <Notice tone="bad">Sign-in refused: {state.message}</Notice>
        ) : (
          <p className="muted" role="status">Completing sign-in…</p>
        )}
        {state.kind !== "done" && state.kind !== "error" && <p className="muted">{LOGIN_BUILD_NOTE}</p>}
        <p>
          <Link href="/session">Back to Session &amp; Sign-in</Link>
        </p>
      </div>
    </>
  );
}
