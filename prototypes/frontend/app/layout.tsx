import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";
import "./globals.css";
import { SafetyBanner } from "../src/components/SafetyBanner";
import { ModeIndicator } from "../src/components/ModeIndicator";
import { getApiMode } from "../src/lib/mode";

export const metadata: Metadata = {
  title: "BRAIN NEXUS operator console — PROTOTYPE",
  description: "PROTOTYPE — not the official baseline; not evidence for any task/gate.",
};

const NAV = [
  { href: "/", label: "Dashboard" },
  { href: "/platforms", label: "Platforms" },
  { href: "/approvals", label: "Approvals" },
  { href: "/spend", label: "Spend" },
];

export default function RootLayout({ children }: { children: ReactNode }) {
  const mode = getApiMode();
  return (
    <html lang="en">
      <body>
        <a className="skip-link" href="#main">Skip to main content</a>
        <header>
          <SafetyBanner />
          <ModeIndicator mode={mode} />
          <p className="proto-note">
            PROTOTYPE — not the official baseline; not evidence for any task/gate. All data is{" "}
            <span className="synthetic-label">SYNTHETIC</span>.
          </p>
          <nav aria-label="Primary">
            <ul>
              {NAV.map((n) => (
                <li key={n.href}>
                  <Link href={n.href}>{n.label}</Link>
                </li>
              ))}
            </ul>
          </nav>
        </header>
        <main id="main" tabIndex={-1}>
          {children}
        </main>
        <footer>
          <p>BRAIN NEXUS 5.0.2-RC4 frontend prototype · Engineering sandbox only · No real provider calls.</p>
        </footer>
      </body>
    </html>
  );
}
