import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import "./globals.css";
import { SafetyBanner } from "../src/components/SafetyBanner";
import { SyntheticLabel } from "../src/components/SyntheticLabel";
import { PortalGuard } from "../src/components/m41/PortalGuard";
import { OldBanner } from "../src/components/m45/OldBanner";
import { StopBanner } from "../src/components/m45/WorkStops";
import { FooterName } from "../src/components/shell/Look";
import { PageTabs } from "../src/components/shell/PageTabs";
import { ScrollAreas } from "../src/components/shell/ScrollAreas";
import { ShellStatusProvider } from "../src/components/shell/ShellStatus";
import { BottomNav } from "../src/components/shell/BottomNav";
import { Sidebar } from "../src/components/shell/Sidebar";
import { Topbar } from "../src/components/shell/Topbar";
import { Trail, TrailProvider } from "../src/components/shell/Trail";
import { sessionOnly } from "../src/lib/dev-principal";
import { getApiMode } from "../src/lib/mode";
import { RELEASE_REF } from "../src/lib/nav";

export const metadata: Metadata = {
  // the title is written by the top bar: it names the open page
  description: "PROTOTYPE — not the official baseline; not evidence for any task/gate.",
};

export const viewport: Viewport = {
  themeColor: "#0a111c",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  const mode = getApiMode();
  return (
    <html lang="en">
      <body>
        <a className="skip-link" href="#main">Skip to main content</a>
        <ShellStatusProvider mode={mode} dev={!sessionOnly()}>
          <TrailProvider>
          <div className="app">
            <Topbar />
            <Sidebar />
            <div className="workspace">
              {mode === "offline-demo" ? <SafetyBanner mode={mode} /> : null}
              <main id="main" tabIndex={-1}>
                <Trail />
                <ScrollAreas />
                <PageTabs />
                <OldBanner />
                <StopBanner />
                <PortalGuard>{children}</PortalGuard>
              </main>
              <footer className="app-footer">
                {mode === "offline-demo" ? (
                  <>
                    <p>
                      PROTOTYPE — not the official baseline; not evidence for any task/gate. All data is <SyntheticLabel />.
                    </p>
                    <p>
                      BRAIN NEXUS {RELEASE_REF} frontend prototype · Engineering sandbox only · No real provider calls.
                    </p>
                  </>
                ) : (
                  <p><FooterName /> · Every file and every piece of content says itself whether it is a TEST FIXTURE or REAL AI GENERATED.</p>
                )}
              </footer>
            </div>
            <BottomNav />
          </div>
          </TrailProvider>
        </ShellStatusProvider>
      </body>
    </html>
  );
}
