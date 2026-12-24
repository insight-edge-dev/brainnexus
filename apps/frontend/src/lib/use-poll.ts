import { useEffect } from "react";

/** Calls `refresh` every `ms` while `on` and while the tab is visible (new content appears by itself). */
export function usePoll(refresh: () => void, ms: number, on: boolean) {
  useEffect(() => {
    if (!on) return;
    const t = window.setInterval(() => {
      if (document.visibilityState === "visible") refresh();
    }, ms);
    return () => window.clearInterval(t);
  }, [refresh, ms, on]);
}

/** A client's team follows its work closely; each read of a platform administrator is recorded, so it repeats less often. */
export const pollMs = (admin: boolean) => (admin ? 60_000 : 15_000);
