"use client";

/** Mission 45: whether the window is as narrow as a phone. The server cannot know it and answers "no". */
import { useCallback, useSyncExternalStore } from "react";

export function useNarrow(px = 720): boolean {
  const q = `(max-width: ${px}px)`;
  const subscribe = useCallback((f: () => void) => {
    const m = window.matchMedia(q);
    m.addEventListener("change", f);
    return () => m.removeEventListener("change", f);
  }, [q]);
  return useSyncExternalStore(subscribe, () => window.matchMedia(q).matches, () => false);
}
