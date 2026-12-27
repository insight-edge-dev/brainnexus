"use client";

/**
 * The look a client's people see when a reseller looks after their client (Mission 45, CA44-V4C24): name, logo and two colours. The server says
 * which one (GET /portal/me, `look`); without one everything stays as it always was. The operator of the platform stays named in the footer.
 */
import { useEffect } from "react";
import type { PortalLook } from "../../contracts/generated";
import { useShellStatus } from "./ShellStatus";

const NAME = "Brain Nexus";
const BUTTON = ["--primary", "--primary-hover"], ACCENT = ["--accent", "--accent-text", "--primary-text"];

export function useLook(): PortalLook | null {
  const look = useShellStatus().shown.portal?.look ?? null;
  const button = look?.button_colour ?? null, accent = look?.accent_colour ?? null;
  useEffect(() => {
    const root = document.documentElement.style;
    const set = (names: string[], colour: string | null) => names.forEach((n) => (colour ? root.setProperty(n, colour) : root.removeProperty(n)));
    set(BUTTON, button);
    set(ACCENT, accent);
    return () => set([...BUTTON, ...ACCENT], null);
  }, [button, accent]);
  return look;
}

export function LookBrand({ look }: { look: PortalLook }) {
  return (
    <>
      {look.logo ? (
        // eslint-disable-next-line @next/next/no-img-element -- authorized same-origin bytes, not a static asset
        <img src={`/api/sandbox/portal/look/preview?v=${look.logo.version}`} alt="" data-testid="look-logo" style={{ flex: "none", maxHeight: "2.3rem", maxWidth: "7rem", objectFit: "contain", borderRadius: "var(--round-sm)", ...(look.logo.on_dark ? {} : { background: "white", padding: "0.2rem 0.35rem" }) }} />
      ) : null}
      <span className="brand-text" style={{ display: "inline-flex", alignItems: "center", minHeight: "2.3rem" }}>
        <span className="brand-name" data-testid="look-name" style={{ letterSpacing: "0.02em" }}>{look.name}</span>
        <span className="sr-only">, to the overview</span>
      </span>
    </>
  );
}

/** The name of the application for the reader: that of the reseller for the people of its clients. For every page a client can open. */
export function AppName() {
  return <>{useShellStatus().shown.portal?.look?.name ?? NAME}</>;
}

/** Who runs the platform is said on every page, also under another name. */
export function FooterName() {
  const look = useShellStatus().shown.portal?.look ?? null;
  return <>{look ? `${look.name}, on the platform ${NAME}` : NAME}</>;
}
