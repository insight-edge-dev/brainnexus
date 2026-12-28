import { useEffect } from "react";

/** Calls `refresh` every `ms` while `on` and while the tab is visible (new content appears by itself), and at once when
 *  the tab is opened again or the network is back. Give it the `poll` of `useSandbox`. */
export function usePoll(refresh: () => void, ms: number, on: boolean) {
  useEffect(() => {
    if (!on) return;
    const t = window.setInterval(() => {
      if (document.visibilityState === "visible") refresh();
    }, ms);
    const now = () => document.visibilityState === "visible" && refresh();
    document.addEventListener("visibilitychange", now);
    window.addEventListener("online", now);
    return () => {
      window.clearInterval(t);
      document.removeEventListener("visibilitychange", now);
      window.removeEventListener("online", now);
    };
  }, [refresh, ms, on]);
}

/** A client's team follows its work closely; each read of a platform administrator is recorded, so it repeats less often. */
export const pollMs = (admin: boolean) => (admin ? 60_000 : 15_000);
