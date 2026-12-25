import type { ApiMode } from "../../lib/mode";
import type { WorkspaceScope } from "../m37/common";
import type { Desk } from "./parts";

/** What this person may do, from the scope the backend reported. */
export function deskOf(mode: ApiMode, scope: WorkspaceScope): Desk {
  const roles = scope.roles ?? [];
  const viewer = roles.includes("client_viewer");
  // A client administrator is always tenant-wide; the context lists every brand by name, so the role is what tells it.
  const clientAdmin = !scope.admin && !viewer && roles.includes("tenant_admin");
  return {
    mode, at: { tenant: scope.tenantParam, brand: scope.brandId }, admin: scope.admin, viewer, brandOnly: !scope.admin && !clientAdmin, actorId: scope.actorId,
    clientAdmin,
    author: !scope.admin && !viewer && (roles.includes("brand_editor") || roles.includes("publisher")),
    chooser: !viewer && ["tenant_admin", "publisher", "brand_editor", "platform_admin"].some((r) => roles.includes(r)),
  };
}
