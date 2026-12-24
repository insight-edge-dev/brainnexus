"use client";

/**
 * Mission 42: the state "a client and a brand must be selected". The backend answered; nothing is down. Used by
 * ConnectionError for the backend's own answer (lib/scope-required.ts) and directly by pages that already know there
 * is no brand in scope, so they do not send requests that can only be refused.
 *
 * The selector is the application's organization/brand selector (ScopeBar, real memberships and clients only). What a
 * selection does depends on the route: a tenant-addressed page reloads in place, and the media, connections, analytics
 * and cockpit pages open the client's brand read-only (Mission 43, lib/client-read.ts). The other brand-scoped routes
 * read the signed-in account's own organization only, so the client is opened in the client workspace.
 */
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { SandboxErrorInfo } from "../lib/use-sandbox";
import { clientReadHref, isClientReadPage } from "../lib/client-read";
import { workspaceHref, type MissingScope } from "../lib/scope-required";
import { ScopeBar, useWorkspaceScope } from "./m37/common";
import { Icon } from "./ui/Icon";

export function ScopeRequired({ missing, error = null, onUse }: { missing: MissingScope; error?: SandboxErrorInfo | null; onUse?: (tenantId: string) => void }) {
  const scope = useWorkspaceScope("connected-sandbox");
  const pathname = usePathname();
  const ownOrgOnly = missing === "brand";
  const failed = scope.ctx.state.error ?? scope.clientsError ?? scope.client.state.error;
  const picked = scope.tenantParam;
  const noBrand = !!scope.client.state.data && scope.brands.length === 0;
  const readHref = picked && scope.brandId && pathname && isClientReadPage(pathname) ? clientReadHref(pathname, { tenant_id: picked, brand_id: scope.brandId }) : null;
  return (
    <section data-testid="scope-required" data-state="SCOPE_REQUIRED" data-missing={missing} className="connection-error scope-required">
      <div role="alert">
        <h2>
          <Icon name="users" size={18} /> {scope.settled && !scope.admin ? "Select a brand" : "Select a client and a brand"}
        </h2>
        <p>
          {error ? "The backend is running and answered. " : ""}
          {ownOrgOnly ? "This page shows one brand at a time, and no brand is selected." : "This page shows one client's record, and no client is selected."} Nothing is shown in its place.
        </p>
      </div>
      {error ? (
        <p className="small">
          Error code: <code>{error.error_code}</code> ({error.message})
          {error.correlation_id ? (
            <>
              {" "}· Correlation ID: <code data-testid="error-correlation-id">{error.correlation_id}</code>
            </>
          ) : null}
        </p>
      ) : null}
      <ScopeBar scope={scope} testId="scope-required-bar" />
      {failed ? (
        <p className="small" data-testid="scope-required-unavailable">
          The list of clients and brands could not be loaded: {failed.message} (<code>{failed.error_code}</code>).
        </p>
      ) : null}
      {scope.settled && !failed ? (
        <div className="stack" style={{ gap: "0.5rem" }} data-testid="scope-required-next">
          {readHref ? (
            <>
              <p className="small" style={{ margin: 0 }}>
                Open this page for the selected client and brand. It is read-only, and each read is recorded in the audit trail.
              </p>
              <div className="btn-row">
                <Link href={readHref} className="btn btn-primary" data-testid="scope-required-read">
                  Open this brand (read-only)
                </Link>
                <Link href={workspaceHref(pathname)} className="btn" data-testid="scope-required-open">
                  Open the client workspace
                </Link>
              </div>
            </>
          ) : picked && ownOrgOnly ? (
            <>
              <p className="small" style={{ margin: 0 }}>
                This page reads only the brands of your own organization. Continue with the selected client in the client workspace.
              </p>
              <div>
                <Link href={workspaceHref(pathname)} className="btn btn-primary" data-testid="scope-required-open">
                  Open the client workspace
                </Link>
              </div>
            </>
          ) : picked && onUse ? (
            <div>
              <button type="button" className="btn btn-primary" onClick={() => onUse(picked)} data-testid="scope-required-use">
                Use this client
              </button>
            </div>
          ) : scope.admin ? (
            <p className="small" style={{ margin: 0 }}>
              {scope.options.length > 1 ? "Select a client in the Organization list." : "There is no client yet."}{" "}
              <Link href="/platform/clients">All clients and onboarding</Link>
            </p>
          ) : null}
          {noBrand && (picked || !scope.admin) ? (
            <p className="small" style={{ margin: 0 }} data-testid="scope-required-no-brand">
              This organization has no brand yet.{" "}
              {picked ? <Link href={`/platform/clients/${encodeURIComponent(picked)}`}>Add a brand to this client</Link> : "Ask your administrator to add one."}
            </p>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
