"use client";

/**
 * Batch 9 lane 5: choose among the sandbox dev principals the operator configured server-side
 * (BN_SANDBOX_API_PRINCIPALS). Shows labels only; each principal keeps its own backend-enforced tenant/brand scope,
 * so switching never widens access (the brand list then comes from GET /sandbox/v1/brands for that principal).
 * Hidden when fewer than two principals are configured, in Offline Demo Mode, and ignored while signed in.
 */
import { useEffect, useId, useState } from "react";
import type { ApiMode } from "../lib/mode";

interface Info {
  labels: string[];
  current: string | null;
  session_overrides: boolean;
}

export function DevPrincipalSwitch({ mode }: { mode: ApiMode }) {
  const id = useId();
  const [info, setInfo] = useState<Info | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (mode !== "connected-sandbox") return;
    let cancelled = false;
    fetch("/api/dev-principal", { cache: "no-store", credentials: "include" })
      .then((r) => (r.ok ? r.json() : null))
      .then((j: unknown) => {
        if (cancelled || !j || typeof j !== "object") return;
        const o = j as Record<string, unknown>;
        const labels = Array.isArray(o.labels) ? o.labels.filter((x): x is string => typeof x === "string") : [];
        setInfo({ labels, current: typeof o.current === "string" ? o.current : null, session_overrides: o.session_overrides === true });
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [mode]);
  if (!info || info.labels.length < 2 || info.session_overrides) return null; // signed in: there is nothing to choose
  async function choose(label: string) {
    setBusy(true);
    setError(null);
    try {
      const r = await fetch("/api/dev-principal", {
        method: "POST",
        headers: { "content-type": "application/json", accept: "application/json" },
        body: JSON.stringify({ label }),
        credentials: "include",
      });
      if (!r.ok) throw new Error(`The account could not be changed (HTTP ${r.status}).`);
      window.location.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The account could not be changed.");
      setBusy(false);
    }
  }
  return (
    <div className="field" data-testid="dev-principal">
      <label htmlFor={id}>Development account</label>
      <select id={id} className="select" value={info.current ?? ""} disabled={busy} onChange={(e) => choose(e.target.value)} data-testid="dev-principal-select">
        {info.labels.map((l) => (
          <option key={l} value={l}>
            {l}
          </option>
        ))}
      </select>
      <span className="small muted">
        Development only. Each account sees only its own client and brands; changing the account never gives more rights. Its decisions never count as those of a real person.
      </span>
      {error && <span className="small" role="alert">{error}</span>}
    </div>
  );
}
