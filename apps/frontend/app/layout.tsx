import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import "./globals.css";
import { SafetyBanner } from "../src/components/SafetyBanner";
import { SyntheticLabel } from "../src/components/SyntheticLabel";
import { PortalGuard } from "../src/components/m41/PortalGuard";
import { ShellStatusProvider } from "../src/components/shell/ShellStatus";
import { Sidebar } from "../src/components/shell/Sidebar";
import { Topbar } from "../src/components/shell/Topbar";
import { sessionOnly } from "../src/lib/dev-principal";
import { getApiMode } from "../src/lib/mode";
import { PROTOTYPE_VERSION, RELEASE_REF } from "../src/lib/nav";

export const metadata: Metadata = {
  title: "BRAIN NEXUS — AI Content Automation Command Center (PROTOTYPE)",
  description: "PROTOTYPE — not the official baseline; not evidence for any task/gate.",
};

export const viewport: Viewport = {
  themeColor: "#0B1120",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  const mode = getApiMode();
  return (
    <html lang="en">
      <body>
        <a className="skip-link" href="#main">Skip to main content</a>
        <ShellStatusProvider mode={mode} dev={!sessionOnly()}>
          <div className="app">
            <Sidebar />
            <div className="workspace">
              <Topbar />
              <SafetyBanner mode={mode} />
              <main id="main" tabIndex={-1}>
                <PortalGuard>{children}</PortalGuard>
              </main>
              <footer className="app-footer">
                <p>
                  PROTOTYPE — not the official baseline; not evidence for any task/gate.{" "}
                  {mode === "offline-demo" ? (
                    <>
                      All data is <SyntheticLabel />.
                    </>
                  ) : (
                    "Every file and every piece of content says itself whether it is a TEST FIXTURE or REAL AI GENERATED."
                  )}
                </p>
                <p>
                  BRAIN NEXUS {RELEASE_REF} frontend prototype {PROTOTYPE_VERSION} · Engineering sandbox only ·{" "}
                  {mode === "offline-demo" ? "No real provider calls." : "Real providers are used only with a recorded approval."}
                </p>
              </footer>
            </div>
          </div>
        </ShellStatusProvider>
      </body>
    </html>
  );
}
