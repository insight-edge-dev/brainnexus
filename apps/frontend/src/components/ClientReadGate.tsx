"use client";

/**
 * Mission 43: the frame of a page a Super Admin opened for one client (lib/client-read.ts). It says whose records are
 * shown and that they are read-only, and it mounts the page again when the client or brand changes, so data of one client
 * is never left under the name of another. Without a client in the address the page is unchanged.
 */
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { createContext, useContext, type ReactNode } from "react";
import { clientReadOf, type ClientRead } from "../lib/client-read";
import type { ApiMode } from "../lib/mode";
import { Icon } from "./ui/Icon";

const Reading = createContext<ClientRead | null>(null);

/** The client this page is showing to a Super Admin, or null (the signed-in account's own organization). */
export function useClientRead(): ClientRead | null {
  return useContext(Reading);
}

export function ClientReadGate({ mode, children }: { mode: ApiMode; children: ReactNode }) {
  const pathname = usePathname();
  const scope = clientReadOf(pathname, useSearchParams());
  if (mode !== "connected-sandbox" || !scope) return <>{children}</>;
  return (
    <Reading.Provider key={`${scope.tenant_id}/${scope.brand_id}`} value={scope}>
      <div className="notice info" data-testid="client-read" data-tenant={scope.tenant_id} data-brand={scope.brand_id} style={{ marginBottom: "1rem" }}>
        <Icon name="lock" size={16} />
        <div>
          <strong>
            Reading client <code>{scope.tenant_id}</code>, brand <code>{scope.brand_id}</code>. Read-only.
          </strong>{" "}
          Each read is recorded in the audit trail. Only the client&apos;s own team changes these records.{" "}
          <Link href={pathname} data-testid="client-read-change">
            Choose another client or brand
          </Link>
        </div>
      </div>
      {children}
    </Reading.Provider>
  );
}

/** Forms and tools that create or change records: not rendered while reading a client. */
export function OwnRecordsOnly({ children }: { children: ReactNode }) {
  return useClientRead() ? null : <>{children}</>;
}
