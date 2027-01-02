/** Mission 45: what is measured, what ends soon, what waits and what warns (/sandbox/v1/guardian). No keys, no content of a client. */
import type {
  BackupHealth, BalanceIn, BalanceStatement, BalanceStatementList, ConnectorRecordIn, ConnectorReviewIn, ConnectorState, ConnectorStateList, ConnectorStopIn, EndingList, EndItem, EndReportIn, EndsList, EventKeepingIn, EventKeepingView, GuardianAlertDetail, GuardianAlertList, GuardianConnectionList, GuardianLink, GuardianLinkList, GuardianOverview, GuardianPass, OpenOrderList, SettledOrder, SettleIn,
  LinkCheckIn, PriorityIn, PriorityOut, ProviderErrorList, ProviderHealth, ProviderKeyList, ProviderPlan, ProviderPlanIn, ProviderPlanTestIn, QueueView, Receiver, ReceiverChangeIn, ReceiverDelivery, ReceiverIn, ReceiverList, RefusedRequestList, Renewal, RenewalChangeIn, RenewalDetail,
  RenewalIn, RenewalList, RenewalProofIn, RenewalRetireIn,
} from "../contracts/generated";
import { intentKey, qs, registerErrorText, seg } from "./multiclient-client";
import { sandboxGet, sandboxPost } from "./sandbox-client";

registerErrorText({
  SECRET_REFUSED: "This looks like a key or a password. Enter only its name.",
  RAN_OUT: "This entry ran out. Record its renewal first.",
  RETIRED: "This entry is out of use.",
  ALREADY_THERE: "There is an entry with this name already.",
  CHECKS_OFF: "Checks of outside addresses are switched off on this computer.",
  ALREADY_WAITING: "A record of this connector waits for the second person already.",
  NOTHING_TO_STOP: "No record of this connector counts or waits.",
  CONNECTOR_RECORD_ENDED: "The last day of this record is over. Record it again.",
  PLAN_UNCHANGED: "This plan is on record already. Tick the box if only its conditions changed.",
  NOT_WAITING: "This run does not wait any more.",
  DEPENDENCY_RAN_OUT: "Something this work depends on ran out and its renewal is not recorded.",
  DESTINATION_UNHEALTHY: "A link in this post does not work.",
  RIGHTS_ENDED: "The right to a file in this post is still over. Record its renewal in the media library first.",
  RIGHTS_UNREADABLE: "The record of where a file in this post comes from cannot be read. Add the file again.",
  SECOND_PERSON_REQUIRED: "Another person has to confirm this, not the one who reported it.",
  PAGE_CHANGED: "The page was read again and is not the one you looked at. Look at it once more.",
  FORM_ON_PAGE: "The reading found a form on this page. Try it and say what happened.",
  PROVIDER_KEY_FORM: "This is not complete. Copy it once more, without spaces or line ends.",
  PROVIDER_KEY_OF_ANOTHER: "This looks like a key of another provider. Enter it there.",
  PROVIDER_KEY_NOT_SUPPORTED: "A key of this provider cannot be managed here yet.",
  PROVIDER_APP_REFUSED: "The platform does not know this pair of ID and secret. Nothing was stored, the one before stays in use.",
  PROVIDER_CHECK_OFF: "This server cannot check it at the moment, because connecting accounts is switched off here.",
  PROVIDER_KEY_CLOSED: "There is no key in use to check.",
  KEYBOX_MISSING: "Keys cannot be entered on this installation yet.",
  DESTINATION_NOT_CHECKED: "A link in this post was not checked in the last 24 hours.",
});

const send = <T>(path: string, body: unknown): Promise<T> => sandboxPost<T>(`guardian/${path}`, body, intentKey("guardian"));
const at = (tenant: string | null) => qs({ tenant_id: tenant });

export const guardianApi = {
  overview: () => sandboxGet<GuardianOverview>("guardian/overview"),
  runChecks: () => send<GuardianPass>("checks/run", {}),
  alerts: () => sandboxGet<GuardianAlertList>("guardian/alerts?state=open"),
  seen: (id: string) => send<GuardianAlertDetail>(`alerts/${seg(id)}/seen`, {}),
  endsSoon: (days: number) => sandboxGet<EndsList>(`guardian/ends-soon${qs({ days })}`),
  renewals: () => sandboxGet<RenewalList>("guardian/renewals"),
  renewal: (r: Pick<Renewal, "asset_id" | "tenant_id">) => sandboxGet<RenewalDetail>(`guardian/renewals/${seg(r.asset_id)}${at(r.tenant_id)}`),
  addRenewal: (tenant: string | null, b: RenewalIn) => send<Renewal>(`renewals${at(tenant)}`, b),
  changeRenewal: (r: Renewal, b: RenewalChangeIn) => send<Renewal>(`renewals/${seg(r.asset_id)}/change${at(r.tenant_id)}`, b),
  renew: (r: Renewal, b: RenewalProofIn) => send<Renewal>(`renewals/${seg(r.asset_id)}/renew${at(r.tenant_id)}`, b),
  retire: (r: Renewal, b: RenewalRetireIn) => send<Renewal>(`renewals/${seg(r.asset_id)}/retire${at(r.tenant_id)}`, b),
  links: () => sandboxGet<GuardianLinkList>("guardian/links"),
  checkLink: (b: LinkCheckIn) => send<GuardianLink>("links/check", b),
  connections: () => sandboxGet<GuardianConnectionList>("guardian/connections"),
  refused: () => sandboxGet<RefusedRequestList>("guardian/refused-requests"),
  endings: () => sandboxGet<EndingList>("guardian/endings"),
  reportEnding: (id: string, b: EndReportIn) => send<EndItem>(`endings/${seg(id)}/report`, b),
  confirmEnding: (i: Pick<EndItem, "item_id" | "tenant_id">) => send<EndItem>(`endings/${seg(i.item_id)}/confirm`, { tenant_id: i.tenant_id }),
  providers: () => sandboxGet<ProviderHealth>("guardian/providers"),
  errors: (days: number) => sandboxGet<ProviderErrorList>(`guardian/provider-errors?days=${days}`),
  openOrders: () => sandboxGet<OpenOrderList>("guardian/open-orders"),
  settleOrder: (id: string, b: SettleIn) => send<SettledOrder>(`open-orders/${seg(id)}/settle`, b),
  balance: (b: BalanceIn) => send<BalanceStatement>("balances", b),
  statements: (provider: string) => sandboxGet<BalanceStatementList>(`guardian/balances/${seg(provider)}`),
  connectors: () => sandboxGet<ConnectorStateList>("guardian/connectors"),
  recordConnector: (key: string, b: ConnectorRecordIn) => send<ConnectorState>(`connectors/${seg(key)}/records`, b),
  reviewConnector: (key: string, b: ConnectorReviewIn) => send<ConnectorState>(`connectors/${seg(key)}/review`, b),
  stopConnector: (key: string, b: ConnectorStopIn) => send<ConnectorState>(`connectors/${seg(key)}/stop`, b),
  statePlan: (b: ProviderPlanIn) => send<ProviderPlan>("plans", b),
  testPlan: (provider: string, b: ProviderPlanTestIn) => send<ProviderPlan>(`plans/${seg(provider)}/test`, b),
  backups: () => sandboxGet<BackupHealth>("guardian/backups"),
  eventKeeping: () => sandboxGet<EventKeepingView>("guardian/event-keeping"),
  keepEvents: (b: EventKeepingIn) => send<EventKeepingView>("event-keeping", b),
  queue: () => sandboxGet<QueueView>("guardian/queue"),
  priority: (run: string, b: PriorityIn) => send<PriorityOut>(`queue/${seg(run)}/priority`, b),
  receivers: () => sandboxGet<ReceiverList>("guardian/receivers"),
  addReceiver: (b: ReceiverIn) => send<Receiver>("receivers", b),
  changeReceiver: (id: string, b: ReceiverChangeIn) => send<Receiver>(`receivers/${seg(id)}`, b),
  testReceiver: (id: string) => send<ReceiverDelivery>(`receivers/${seg(id)}/test`, {}),
};

export const providerKeysApi = {
  list: () => sandboxGet<ProviderKeyList>("provider-keys"),
  set: (provider: string, values: Record<string, string>) => sandboxPost<ProviderKeyList>(`provider-keys/${seg(provider)}`, { values }, intentKey("provider-key")),
  check: (provider: string) => sandboxPost<ProviderKeyList>(`provider-keys/${seg(provider)}/check`, {}, intentKey("provider-key")),
  revoke: (provider: string, reason: string) => sandboxPost<ProviderKeyList>(`provider-keys/${seg(provider)}/revoke`, { reason }, intentKey("provider-key")),
  useFile: (provider: string, reason: string) => sandboxPost<ProviderKeyList>(`provider-keys/${seg(provider)}/use-file`, { reason }, intentKey("provider-key")),
};

export type State = "ok" | "warning" | "critical" | "unknown" | "ended";
export const STATE_TEXT: Record<State, string> = { ok: "Good", warning: "Look at it", critical: "Act now", unknown: "Not known", ended: "Has ended" };
export const STATE_BADGE: Record<State, string> = { ok: "badge-ok", warning: "badge-warn", critical: "badge-bad", unknown: "badge-neutral", ended: "badge-bad" };

/** A measured value with its unit. null was not measured and is never shown as zero. */
export function valueText(value: number | null, unit: string): string {
  if (value === null) return "not known";
  const n = value.toLocaleString("en", { maximumFractionDigits: 1 });
  if (unit === "percent") return `${n} %`;
  if (unit === "yes") return value ? "yes" : "no";
  if (unit === "alive") return value ? "running" : "not running";
  return `${n} ${unit}`;
}

/** Money is kept in millionths of a dollar. */
export function balanceText(amount: number | null, unit: string): string {
  if (amount === null) return "not known";
  return unit === "credits" ? `${amount.toLocaleString("en")} credits` : `$${(amount / 1_000_000).toLocaleString("en", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

/** "12.50" → 12500000; null when it is not an amount. */
export function amountFrom(text: string, unit: string): number | null {
  const t = text.trim().replace(/,/g, "");
  if (!(unit === "credits" ? /^\d{1,12}$/ : /^\d{1,9}(\.\d{1,6})?$/).test(t)) return null;
  return unit === "credits" ? Number(t) : Math.round(Number(t) * 1_000_000);
}

export const today = (now = new Date()): string => now.toISOString().slice(0, 10);

export function endText(r: Pick<Renewal, "status" | "end_known" | "ends_on" | "days_left">): string {
  if (r.end_known === "unknown") return "Nobody knows";
  if (r.end_known === "no_end") return "Does not end";
  const d = r.days_left ?? 0;
  return `${r.ends_on} · ${d < 0 ? `ended ${-d} day(s) ago` : d === 0 ? "today" : d === 1 ? "tomorrow" : `in ${d} days`}`;
}
