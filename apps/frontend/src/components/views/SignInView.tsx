"use client";

/**
 * /sign-in?client=<client>&brand=<brand>&as=<person>&next=<page>: one link into one client's dashboard.
 *
 * It ends another client's session, asks the backend for a sign-in to exactly the named client and goes to the identity
 * provider. It grants nothing: the identity provider says who the person is and the backend admits them by their own
 * membership of that client, or refuses. `as` is passed on (OIDC login_hint) to the loopback development identity
 * provider only; with a real provider nothing starts before the person presses the button.
 */
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { authApi, safeIdpUrl } from "../../lib/auth-client";
import type { ApiMode } from "../../lib/mode";
import { CLIENT_ID, askedFor, rememberNext, takeNext } from "../../lib/sign-in-link";
import { errText } from "../forms/shared";
import { Notice, PageHeader } from "../ui/primitives";

const LOOPBACK = new Set(["127.0.0.1", "localhost", "[::1]"]);

interface Ask {
  client: string;
  brand: string | null;
  as: string | null;
  next: string | null;
}

function readAsk(): Ask | null {
  const q = new URLSearchParams(window.location.search);
  const ok = (v: string | null) => (v && CLIENT_ID.test(v) ? v : null);
  const client = ok(q.get("client"));
  return client ? { client, brand: ok(q.get("brand")), as: ok(q.get("as")), next: q.get("next") } : null;
}

export function SignInView({ mode }: { mode: ApiMode }) {
  const [ask, setAsk] = useState<Ask | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [ready, setReady] = useState<string | null>(null); // a real provider's address, opened by the person
  const ran = useRef(false);
  const start = useCallback(async (a: Ask) => {
    setError(null);
    try {
      const now = await authApi.session();
      if (now.state === "SIGNED_IN") await authApi.logout();
      rememberNext(a.next);
      askedFor(a.client, a.brand);
      const r = await authApi.login({ redirect_uri: `${window.location.origin}/auth/callback`, tenant_id: a.client, brand_id: a.brand });
      const url = safeIdpUrl(r.authorization_url);
      if (!url) throw new Error("The backend returned an identity provider address this console does not open.");
      const to = new URL(url);
      if (!LOOPBACK.has(to.hostname)) return setReady(to.href);
      if (a.as) to.searchParams.set("login_hint", a.as);
      window.location.assign(to.href);
    } catch (e) {
      takeNext();
      setError(errText(e));
    }
  }, []);
  useEffect(() => {
    if (ran.current || mode !== "connected-sandbox") return;
    ran.current = true;
    const a = readAsk();
    queueMicrotask(() => {
      setAsk(a);
      if (a) void start(a);
      else setError("This link names no client.");
    });
  }, [mode, start]);
  return (
    <>
      <PageHeader eyebrow="Administration · Access" title="Sign in" subtitle={ask ? `Opening the dashboard of ${ask.client}${ask.brand ? ` / ${ask.brand}` : ""}.` : "Opening a client's dashboard."} />
      <div className="stack" data-testid="sign-in" data-state={mode !== "connected-sandbox" ? "OFFLINE" : error ? "error" : ready ? "ready" : "working"}>
        {mode !== "connected-sandbox" ? (
          <Notice tone="warn">Offline Demo Mode has no sign-in.</Notice>
        ) : error ? (
          <>
            <Notice tone="bad">Sign-in could not start: {error}</Notice>
            {ask ? (
              <p>
                <button type="button" className="btn btn-primary" onClick={() => void start(ask)}>
                  Try again
                </button>
              </p>
            ) : null}
          </>
        ) : ready ? (
          <p>
            <a className="btn btn-primary" href={ready}>
              Continue to the identity provider
            </a>
          </p>
        ) : (
          <p className="muted" role="status">
            Going to the identity provider…
          </p>
        )}
        <p>
          <Link href="/session">Session &amp; Sign-in</Link>
        </p>
      </div>
    </>
  );
}
