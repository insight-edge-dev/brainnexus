"use client";

/** The hook of audience.ts, apart from it: server modules read the names there and may not import a hook. */
import { useSyncExternalStore } from "react";
import { isClientAudience, onAudienceChange } from "./audience";

/** A page that shows a service's name calls this once, so that it draws again when the portal is known. */
export const useClientAudience = (): boolean => useSyncExternalStore(onAudienceChange, isClientAudience, () => false);
