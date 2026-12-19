"use client";

import { useCallback } from "react";
import type { ApiMode } from "./mode";
import { offlineSample } from "./sandbox-client";
import { useSandbox } from "./use-sandbox";

/**
 * Loads one console resource. Connected Sandbox Mode calls the BFF (validateWire on the response);
 * Offline Demo Mode resolves the bundled synthetic sample through the same wire check. Either way a
 * contract violation becomes the error state, never partially rendered data.
 */
export function useConsoleResource<T>(mode: ApiMode, loader: () => Promise<T>, sample: T) {
  const load = useCallback(() => (mode === "offline-demo" ? offlineSample(sample) : loader()), [mode, loader, sample]);
  return useSandbox<T>("connected-sandbox", load);
}

/** Brand picker state shared by the workflow consoles (first brand by default). */
export function pickBrand(items: { brand_id: string }[] | undefined, chosen: string): string {
  if (chosen && items?.some((b) => b.brand_id === chosen)) return chosen;
  return items?.[0]?.brand_id ?? "";
}
