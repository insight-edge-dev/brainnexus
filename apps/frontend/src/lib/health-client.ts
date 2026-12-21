/**
 * Read-only monitoring reads for /health (home lane E). GET /sandbox/v1/watchdog/state is optional: a backend without
 * it is shown as unavailable, never as "healthy". Nothing here acknowledges, restarts or unfreezes anything.
 */
import type { WatchdogStateOut } from "../contracts/generated";
import { optionalGet, type Optional } from "./optional";

export type { WatchdogFreezeOut, WatchdogIncidentOut, WatchdogServiceOut, WatchdogStateOut } from "../contracts/generated";

export const healthApi = {
  watchdog: (): Promise<Optional<WatchdogStateOut>> => optionalGet<WatchdogStateOut>("watchdog/state", "watchdog state"),
};
