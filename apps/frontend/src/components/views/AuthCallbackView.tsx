"use client";

/**
 * /auth/callback: the allowlisted redirect URI for lane E OIDC sign-in. Reads `code` and `state` from the query
 * once and POSTs them through the BFF (/api/auth/callback). The session arrives only as an HttpOnly cookie; this
 * page never stores or displays a token or the code. An invited person comes back here too; their invitation is then used.
 */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import { SandboxApiError } from "../../lib/sandbox-client";
import { authApi, ownBrands, safeIdpUrl, type OwnBrand } from "../../lib/auth-client";
import { errText } from "../forms/shared";
import { SyntheticLabel } from "../SyntheticLabel";
import { Notice, PageHeader } from "../ui/primitives";
import { askedFor, rememberClient, rememberNext, takeAsked, takeInvitation, takeNext } from "../../lib/sign-in-link";
import { sessionDisplayName } from "../../lib/session-reader";
import { useShellStatus } from "../shell/ShellStatus";

type State = { kind: "idle" | "working" } | { kind: "done"; actor: string } | { kind: "error"; message: string } | { kind: "brands"; client: string; next: string | null; brands: OwnBrand[] };

export function AuthCallbackView({ mode }: { mode: ApiMode }) {
  const offline = mode === "offline-demo";
  const [state, setState] = useState<State>({ kind: "idle" });
  const [going, setGoing] = useState(false);
  const ran = useRef(false);
  const router = useRouter();
  const { refreshAuth } = useShellStatus();
  useEffect(() => {
    if (offline || ran.current) return;
    ran.current = true;
    const q = new URLSearchParams(window.location.search);
    const asked = takeAsked();
    const invited = takeInvitation();
    const code = q.get("code");
    const st = q.get("state");
    // Drop code/state from the address bar and history before anything else.
    window.history.replaceState(null, "", window.location.pathname);
    if (!code || !st) {
      queueMicrotask(() => setState({ kind: "error", message: "The identity provider did not return a code and state." }));
      return;
    }
    queueMicrotask(() => setState({ kind: "working" }));
    const back = { code, state: st, redirect_uri: `${window.location.origin}/auth/callback` };
    (invited ? authApi.invitationComplete({ ...back, tenant_id: invited.client, token: invited.token }) : authApi.callback(back)).then(
      (s) => {
        rememberClient(s.scope.tenant_id);
        setState({ kind: "done", actor: sessionDisplayName(s) });
        refreshAuth();
        const next = takeNext() ?? (invited ? "/" : null);
        if (next) router.replace(next);
      },
      (e: unknown) => {
        const brands = invited || !asked ? [] : ownBrands(e);
        if (brands.length && asked) return setState({ kind: "brands", client: asked, next: takeNext(), brands });
        setState({
          kind: "error",
          message: `${errText(e)}${!invited && asked && e instanceof SandboxApiError && e.status === 403 ? ` This account has no access to ${asked}, which this sign-in asked for.` : ""}`,
        });
      },
    );
  }, [offline, refreshAuth, router]);
  // The backend signs in to exactly what was asked for, so the brand needs a sign-in of its own. It starts here at once.
  async function openBrand(client: string, brand: string, next: string | null) {
    setGoing(true);
    try {
      rememberNext(next ?? "/");
      askedFor(client, brand);
      const url = safeIdpUrl((await authApi.login({ redirect_uri: `${window.location.origin}/auth/callback`, tenant_id: client, brand_id: brand })).authorization_url);
      if (!url) throw new Error("The address of the sign-in service is not a safe one and was not opened.");
      window.location.assign(url);
    } catch (e) {
      setGoing(false);
      setState({ kind: "error", message: errText(e) });
    }
  }
  return (
    <>
      <PageHeader eyebrow="Administration · Access" title="Completing sign-in" subtitle="Exchanging the identity provider response for a server-side session." />
      <div className="stack" data-testid="auth-callback" data-state={offline ? "OFFLINE" : state.kind}>
        {offline ? (
          <Notice tone="warn">Offline Demo Mode: sign-in cannot complete here. <SyntheticLabel /></Notice>
        ) : state.kind === "done" ? (
          <Notice tone="ok">Signed in as {state.actor}. Roles are display only; the system decides every authorization.</Notice>
        ) : state.kind === "brands" ? (
          <section className="card" data-testid="choose-brand">
            <div className="card-body stack">
              <h2 style={{ margin: 0 }}>{state.brands.length === 1 ? "Open your brand" : "Choose a brand"}</h2>
              <p style={{ margin: 0 }}>Your account belongs to {state.brands.length === 1 ? "one brand" : "single brands"} of this organization, so the sign-in needs the brand. The sign-in service may ask you once more who you are.</p>
              <div className="btn-row">
                {state.brands.map((b) => (
                  <button type="button" key={b.brand_id} className="btn btn-primary" disabled={going} onClick={() => void openBrand(state.client, b.brand_id, state.next)}>
                    {b.name}
                  </button>
                ))}
              </div>
            </div>
          </section>
        ) : state.kind === "error" ? (
          <Notice tone="bad">Sign-in refused: {state.message}</Notice>
        ) : (
          <p className="muted" role="status">Completing sign-in…</p>
        )}
        <p>
          <Link href="/sign-in">Sign in again</Link> · <Link href="/session">Session &amp; Sign-in</Link>
        </p>
      </div>
    </>
  );
}
