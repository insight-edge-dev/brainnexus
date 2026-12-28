/** The roles of a person in words, for every page (Mission 45). An unknown role keeps its own name. */
const ROLE: Record<string, string> = {
  platform_admin: "Platform administrator",
  operator: "Platform operator",
  reviewer: "Platform reviewer",
  tenant_admin: "Administrator",
  brand_editor: "Editor",
  publisher: "Publisher",
  sandbox_approver: "Approver",
  approver: "Approver",
  sandbox_reviewer: "Reviewer",
  financial_reviewer: "Financial reviewer",
  compliance_reviewer: "Compliance reviewer",
  billing_approver: "Billing approver",
  account_owner: "Account owner",
  release_reviewer: "Release reviewer",
  release_human: "Release approver",
  viewer: "Viewer",
  client_viewer: "Read-only",
  platform_client_reader: "Reader of this client",
  founder: "Founder",
  automation_runner: "Automation service",
};
export const roleText = (r: string): string => ROLE[r] ?? r.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
export const rolesText = (r: readonly string[]): string => (r.length ? r.map(roleText).join(", ") : "No role");
