import { useShellStatus } from "../shell/ShellStatus";

/** The name of the tab with a brand's accounts, as the person who is signed in sees it (Mission 45). */
export const useAccountsTab = (): string => (useShellStatus().portal.data?.portal === "client" ? "Accounts for publishing" : "Connected accounts");
