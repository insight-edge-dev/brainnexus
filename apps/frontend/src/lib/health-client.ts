/**
 * Read-only monitoring reads for /health (home lane E). GET /sandbox/v1/watchdog/state is optional: a backend without
 * it is shown as unavailable, never as "healthy". Nothing here restarts or unfreezes anything; a platform administrator can
 * record that they saw an incident (Mission 45), which changes nothing at the watchdog.
 */
import type { IncidentAckIn, IncidentAckList, WatchdogStateOut } from "../contracts/generated";
import { optionalGet, type Optional } from "./optional";
import { sandboxGet, sandboxPost } from "./sandbox-client";

export type { WatchdogFreezeOut, WatchdogIncidentOut, WatchdogServiceOut, WatchdogStateOut } from "../contracts/generated";

export const healthApi = {
  watchdog: (): Promise<Optional<WatchdogStateOut>> => optionalGet<WatchdogStateOut>("watchdog/state", "watchdog state"),
  acknowledgements: () => sandboxGet<IncidentAckList>("platform/incidents/acknowledgements"),
  acknowledge: (body: IncidentAckIn) => sandboxPost<IncidentAckList>("platform/incidents/acknowledgements", body, `incident-${crypto.randomUUID()}`),
};
