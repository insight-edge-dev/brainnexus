/**
 * What an open incident of the watchdog means, in one place for every page (Mission 45). The server never asks the watchdog
 * before an approval, a plan or a release (a test keeps it so); only the AI brain waits with resuming failed work.
 */
export const WATCHDOG_MEANS =
  "The watchdog only watches: an open incident switches nothing off. A person can still approve, plan and release by the usual rules; only the AI brain does not suggest resuming failed work until the incident is closed. Work stops only when a person stops it.";

type Incident = { service_recovered: boolean };

/** Every service answers again: what is left is that a named person closes the record. */
export const onlyToClose = (open: readonly Incident[]): boolean => open.length > 0 && open.every((i) => i.service_recovered);
export const incidentsText = (open: readonly Incident[]): string =>
  !open.length ? "none open" : `${open.length} ${open.length === 1 ? "incident" : "incidents"} ${onlyToClose(open) ? "to close" : "open"}`;
