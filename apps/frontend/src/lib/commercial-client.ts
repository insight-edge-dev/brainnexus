/**
 * Mission 45: prices, plans, clients' credits and documents, supplier costs and clients' data (T29 to T43, T46).
 *
 * Everything is stored and works, and it is commercially switched off: documents are simulated and no payment can happen.
 * An amount that is not known is shown as "not known", never as zero.
 */
import type {
  AddOnOrder,
  BrandLimitIn,
  BrandLimitList,
  CarryOut,
  CaseDecisionIn,
  ClientsCommercial,
  ClientMessageAddresses,
  ClientsData,
  CostReport,
  CreditNoteIn,
  CreditsCorrect,
  CreditsGive,
  CreditsRefund,
  DeletionDecision,
  DeletionPreview,
  EngineReport,
  FxIn,
  GrowthReport,
  FilesLost,
  HoldIn,
  InterfaceKeyIn,
  InterfaceKeyMade,
  InterfaceKeys,
  MessageAddresses,
  MessageAddressIn,
  MessageDecisionIn,
  SigningKey,
  InvoiceList,
  MyData,
  MyPlan,
  OperationReport,
  PaymentAnswer,
  PlanTermsIn,
  PlansWithTerms,
  PriceIn,
  PriceVersions,
  RateIn,
  Second,
  SecondIn,
  Rates,
  SharedCostIn,
  SharedCosts,
  SignupDecision,
  SignupIn,
  SignupLook,
  SignupOffer,
  SignupQueue,
  SignupReceipt,
  SignupState,
  SubscriptionAct,
  SubscriptionStart,
  SubscriptionView,
  SupplierInvoiceIn,
  SupplierInvoiceRef,
  SupplierInvoices,
  SupportLog,
  TaxIn,
  WalletOut,
  WorkExceptionIn,
} from "../contracts/generated";
import { creditsText } from "./credits";
import { formatInt } from "./format";
import { intentKey, qs, registerErrorText, seg } from "./multiclient-client";
import { SandboxApiError, sandboxGet, sandboxPost, sandboxPut } from "./sandbox-client";

type PlanMove = import("../contracts/generated").PlanChange;

const P = "platform/commercial";
const c = (tenant: string) => `${P}/clients/${seg(tenant)}`;
const post = <T>(path: string, body: unknown = {}) => sandboxPost<T>(path, body, intentKey("commercial"));

export interface CostQuery {
  group: string;
  start?: string | null;
  end?: string | null;
  client?: string | null;
  provider?: string | null;
}

export const commercialApi = {
  /** `value` null: no single orders; "": the orders that do not name one. */
  costs: (q: CostQuery, value: string | null = null) => sandboxGet<CostReport>(`${P}/costs${qs({ ...q })}${value === null ? "" : `&value=${encodeURIComponent(value)}`}`),
  cancelOrder: (t: string, id: string, reason: string) => post<{ state: string }>(`${c(t)}/orders/${seg(id)}/cancel`, { reason }),
  engines: (start?: string | null, end?: string | null) => sandboxGet<EngineReport>(`${P}/engines${qs({ start, end })}`),
  operation: (start?: string | null, end?: string | null) => sandboxGet<OperationReport>(`${P}/reports/operation${qs({ start, end })}`),
  growth: (start?: string | null, end?: string | null) => sandboxGet<GrowthReport>(`${P}/reports/growth${qs({ start, end })}`),
  rates: () => sandboxGet<Rates>(`${P}/rates`),
  addRate: (b: RateIn) => post<Rates>(`${P}/rates`, b),
  addFx: (b: FxIn) => post<Rates>(`${P}/exchange-rates`, b),
  shared: () => sandboxGet<SharedCosts>(`${P}/shared-costs`),
  addShared: (b: SharedCostIn) => post<SharedCosts>(`${P}/shared-costs`, b),
  supplierInvoices: () => sandboxGet<SupplierInvoices>(`${P}/supplier-invoices`),
  enterSupplierInvoice: (b: SupplierInvoiceIn) => post<SupplierInvoices>(`${P}/supplier-invoices`, b),
  compareSupplierInvoice: (b: SupplierInvoiceRef) => post<SupplierInvoices>(`${P}/supplier-invoices/compare`, b),
  decideCase: (id: string, b: CaseDecisionIn) => post<SupplierInvoices>(`${P}/billing-cases/${seg(id)}`, b),
  second: (b: SecondIn) => post<Second>(`${P}/second-person`, b),
  prices: () => sandboxGet<PriceVersions>(`${P}/prices`),
  addPrice: (b: PriceIn) => post<PriceVersions>(`${P}/prices`, b),
  plans: () => sandboxGet<PlansWithTerms>(`${P}/plans`),
  setTerms: (plan: string, b: PlanTermsIn) => post<PlansWithTerms>(`${P}/plans/${seg(plan)}/terms`, b),
  clients: () => sandboxGet<ClientsCommercial>(`${P}/clients`),
  subscription: (t: string) => sandboxGet<SubscriptionView>(`${c(t)}/subscription`),
  start: (t: string, b: SubscriptionStart) => post<SubscriptionView>(`${c(t)}/subscription`, b),
  changePlan: (t: string, b: PlanMove) => post<SubscriptionView>(`${c(t)}/subscription/plan`, b),
  act: (t: string, b: SubscriptionAct) => post<SubscriptionView>(`${c(t)}/subscription/action`, b),
  giveException: (t: string, b: WorkExceptionIn) => post<SubscriptionView>(`${c(t)}/work-exception`, b),
  withdrawException: (t: string, reason: string) => post<SubscriptionView>(`${c(t)}/work-exception/withdraw`, { reason }),
  addOn: (t: string, b: AddOnOrder) => post<SubscriptionView>(`${c(t)}/subscription/add-ons`, b),
  credits: (t: string) => sandboxGet<WalletOut>(`${c(t)}/credits`),
  brandLimits: (t: string) => sandboxGet<BrandLimitList>(`${c(t)}/brand-limits`),
  setBrandLimit: (t: string, brand: string, b: BrandLimitIn) => sandboxPut<BrandLimitList>(`${c(t)}/brand-limits/${seg(brand)}`, b),
  // the key belongs to the open form, so a second click or a repeat after a lost answer never gives credits twice
  give: (t: string, b: CreditsGive, key: string) => sandboxPost<WalletOut>(`${c(t)}/credits/give`, b, key),
  correct: (t: string, b: CreditsCorrect, key: string) => sandboxPost<WalletOut>(`${c(t)}/credits/correct`, b, key),
  refund: (t: string, hold: string, b: CreditsRefund, key: string) => sandboxPost<WalletOut>(`${c(t)}/credits/${seg(hold)}/refund`, b, key),
  release: (t: string, hold: string, reason: string) => post<WalletOut>(`${c(t)}/credits/${seg(hold)}/release`, { reason }),
  invoices: (t: string) => sandboxGet<InvoiceList>(`${c(t)}/invoices`),
  setTax: (t: string, i: string, b: TaxIn) => sandboxPut<InvoiceList>(`${c(t)}/invoices/${seg(i)}/tax`, b),
  issue: (t: string, i: string) => post<InvoiceList>(`${c(t)}/invoices/${seg(i)}/issue`),
  discard: (t: string, i: string, reason: string) => post<InvoiceList>(`${c(t)}/invoices/${seg(i)}/discard`, { reason }),
  creditNote: (t: string, i: string, b: CreditNoteIn) => post<InvoiceList>(`${c(t)}/invoices/${seg(i)}/credit-note`, b),
  askPayment: (t: string, i: string) => post<InvoiceList>(`${c(t)}/invoices/${seg(i)}/payment`),
  answerPayment: (t: string, i: string, answer: PaymentAnswer["answer"]) => post<InvoiceList>(`${c(t)}/invoices/${seg(i)}/payment/answer`, { answer }),
  clientsData: () => sandboxGet<ClientsData>(`${P}/client-data`),
  decideDeletion: (t: string, r: string, b: DeletionDecision) => post<ClientsData>(`${c(t)}/deletion/${seg(r)}`, b),
  previewDeletion: (t: string, r: string) => sandboxGet<DeletionPreview>(`${c(t)}/deletion/${seg(r)}`),
  carryOut: (t: string, r: string, b: CarryOut) => post<ClientsData>(`${c(t)}/deletion/${seg(r)}/carry-out`, b),
  filesLost: (t: string, r: string, b: FilesLost) => post<ClientsData>(`${c(t)}/deletion/${seg(r)}/files-lost`, b),
  hold: (t: string, b: HoldIn) => post<ClientsData>(`${c(t)}/legal-holds`, b),
  messageAddresses: () => sandboxGet<ClientMessageAddresses>(`${P}/messages`),
  decideMessageAddress: (t: string, id: string, b: MessageDecisionIn) => post<ClientMessageAddresses>(`${P}/messages/${seg(t)}/${seg(id)}`, b),
  applications: () => sandboxGet<SignupQueue>(`${P}/applications`),
  decideApplication: (id: string, b: SignupDecision) => post<SignupQueue>(`${P}/applications/${seg(id)}`, b),
};

export const myPlanApi = {
  plan: () => sandboxGet<MyPlan>("my-plan"),
  brandLimits: () => sandboxGet<BrandLimitList>("my-plan/brand-limits"),
  setBrandLimit: (brand: string, b: BrandLimitIn) => sandboxPut<BrandLimitList>(`my-plan/brand-limits/${seg(brand)}`, b),
  invoices: () => sandboxGet<InvoiceList>("my-plan/invoices"),
  data: () => sandboxGet<MyData>("my-data"),
  askDeletion: (reason: string) => post<MyData>("my-data/deletion", { reason }),
  withdraw: (id: string) => post<MyData>(`my-data/deletion/${seg(id)}/withdraw`),
  supportLog: () => sandboxGet<SupportLog>("my-data/support-log"),
  keys: () => sandboxGet<InterfaceKeys>("my-data/keys"),
  makeKey: (b: InterfaceKeyIn) => post<InterfaceKeyMade>("my-data/keys", b),
  withdrawKey: (id: string) => post<InterfaceKeys>(`my-data/keys/${seg(id)}/withdraw`),
  messages: () => sandboxGet<MessageAddresses>("my-data/messages"),
  askMessageAddress: (b: MessageAddressIn) => post<MessageAddresses>("my-data/messages", b),
  stopMessageAddress: (id: string) => post<MessageAddresses>(`my-data/messages/${seg(id)}/stop`),
  signingKey: (id: string) => post<SigningKey>(`my-data/messages/${seg(id)}/signing-key`),
  /** The file itself; the server keeps only its fingerprint. */
  async exportFile(withFiles: boolean): Promise<{ blob: Blob; name: string }> {
    let res: Response;
    try {
      res = await fetch("/api/sandbox/my-data/export", {
        method: "POST",
        headers: { "content-type": "application/json", "idempotency-key": intentKey("export") },
        body: JSON.stringify({ with_files: withFiles }),
        cache: "no-store",
        credentials: "include",
      });
    } catch {
      throw new SandboxApiError("The file could not be fetched. Check the connection and try again.", 0, "NETWORK_ERROR", null, true);
    }
    if (!res.ok) {
      const e = (await res.json().catch(() => null)) as { message?: string; error_code?: string; correlation_id?: string } | null;
      throw new SandboxApiError(e?.message ?? `HTTP ${res.status}`, res.status, e?.error_code ?? `HTTP_${res.status}`, e?.correlation_id ?? null, res.status >= 500);
    }
    return { blob: await res.blob(), name: "my-data.zip" };
  },
};

/** The two calls of a person who has no sign-in yet. */
export const signUpApi = {
  offer: () => sandboxGet<SignupOffer>("sign-up"),
  apply: (b: SignupIn) => sandboxPost<SignupReceipt>("sign-up", b, intentKey("sign-up")),
  state: (b: SignupLook) => sandboxPost<SignupState>("sign-up/state", b, intentKey("sign-up-state")),
};

// ---- amounts ------------------------------------------------------------------------------------------------------------
export const NOT_KNOWN = "not known";
const MICROPAISA_PER_RUPEE = 100_000_000;

function grouped(units: number, digits: number, scale: number): string {
  const neg = units < 0 ? "-" : "";
  const abs = Math.abs(units);
  const whole = Math.floor(abs / scale);
  const rest = String(Math.round(abs - whole * scale)).padStart(String(scale).length - 1, "0");
  const cut = rest.replace(/0+$/, "").padEnd(2, "0").slice(0, digits);
  return `${neg}${formatInt(whole)}.${cut}`;
}

/** Rupees from millionths of a paisa. Small amounts keep up to four digits, so that a small cost does not look like nothing. */
export function rupees(micropaisa: number | null | undefined): string {
  if (micropaisa === null || micropaisa === undefined) return NOT_KNOWN;
  const small = Math.abs(micropaisa) < 100 * MICROPAISA_PER_RUPEE;
  const unit = small ? 10_000 : 1_000_000; // four or two digits after the point
  const n = Math.round(micropaisa / unit);
  if (n === 0 && micropaisa !== 0) return "less than ₹0.0001";
  const t = grouped(n, small ? 4 : 2, small ? 10_000 : 100);
  return t.startsWith("-") ? `-₹${t.slice(1)}` : `₹${t}`;
}

export function rupeesOfPaisa(paisa: number | null | undefined, missing = "not decided"): string {
  return paisa === null || paisa === undefined ? missing : rupees(paisa * 1_000_000);
}

export function money(currency: string, micro: number | null | undefined): string {
  if (micro === null || micro === undefined) return NOT_KNOWN;
  const t = grouped(micro, 6, 1_000_000);
  return currency === "USD" ? `$${t}` : currency === "INR" ? `₹${t}` : `${currency} ${t}`;
}

export const creditsOrUnknown = (micro: number | null | undefined) => (micro === null || micro === undefined ? NOT_KNOWN : creditsText(micro));

/** "12.5" → 12500000 with six digits; null when it is no amount of at most `digits` digits after the point. */
export function unitsOf(typed: string, digits: number): number | null {
  const m = /^(-?)(\d{1,12})(?:\.(\d*))?$/.exec(typed.trim());
  if (!m || (m[3] ?? "").length > digits) return null;
  const n = Number(`${m[2]}${(m[3] ?? "").padEnd(digits, "0")}`);
  return Number.isSafeInteger(n) ? (m[1] ? -n : n) : null;
}

/** The other way: 12500000 → "12.5", for a field that a person goes on editing. */
export function typedOf(units: number | null | undefined, digits: number): string {
  if (units === null || units === undefined) return "";
  const s = String(Math.abs(units)).padStart(digits + 1, "0");
  const rest = s.slice(-digits).replace(/0+$/, "");
  return `${units < 0 ? "-" : ""}${s.slice(0, -digits)}${rest ? `.${rest}` : ""}`;
}

/** The day in India of a moment; `before` counts a moment that ends a period to the day it ends. */
export function indiaDay(iso: string | null | undefined, before = false): string {
  const t = iso ? Date.parse(iso) : NaN;
  return Number.isNaN(t) ? "—" : new Date(t + 5.5 * 3600_000 - (before ? 1 : 0)).toISOString().slice(0, 10);
}
export const dayOf = (iso: string | null | undefined) => (iso ? iso.slice(0, 10) : "—");

// ---- words ----------------------------------------------------------------------------------------------------------------
export const CLASS_TEXT: Record<string, string> = {
  reconciled: "Confirmed by the provider's invoice",
  measured: "Measured",
  estimated: "Estimated",
  unknown: "Not known",
  not_charged: "Not charged",
  simulated: "Simulated",
};
export const STATE_TEXT: Record<string, string> = {
  draft: "Not started",
  trial: "Trial",
  active: "Active",
  grace: "Payment late, still working",
  suspended: "Paused",
  expired: "Ended",
};
export const EVENT_TEXT: Record<string, string> = {
  agreed: "Terms agreed",
  started: "Subscription started",
  trial_started: "Trial started",
  renewed: "Next period began",
  period_started: "Next period began",
  suspended: "Paused",
  restored: "Resumed",
  expired: "Ended",
  plan_changed: "Plan changed",
  change_planned: "Plan change planned",
  end_planned: "End planned",
  end_cancelled: "End taken back",
  add_on_ordered: "Extra ordered",
  credits_added: "Extra credits added",
  limit_added: "Limit raised",
  after_end_changed: "Decided what happens after the end",
};
export const ENTRY_TEXT: Record<string, string> = {
  grant: "Credits received",
  reserve: "Held for a piece",
  settle: "Used by a piece",
  release: "Given back",
  adjustment: "Corrected",
  expiry: "Ended unused",
};
export const PAYMENT_TEXT: Record<string, string> = {
  not_needed: "No payment needed",
  open: "Open",
  waiting: "Payment waits (simulated)",
  failed: "Payment failed (simulated)",
  paid: "Paid (simulated)",
};
export const DOCUMENT_TEXT: Record<string, string> = { DRAFT: "Draft", ISSUED: "Issued", DISCARDED: "Discarded" };
export const say = (map: Record<string, string>, key: string | null | undefined) => (key ? (map[key] ?? key.replace(/[_.]/g, " ").toLowerCase()) : "—");

registerErrorText({
  INTERFACE_OFF: "The operator has not switched this on. No other system can read anything.",
  MESSAGES_OFF: "The operator has not switched this on. No message is sent.",
  MAKER_NOT_ADMIN: "The team list does not name you as an administrator of the whole client, so a key of yours would end at once.",
  ADDRESS_EXISTS: "This address is on the list already.",
  TOO_MANY_ADDRESSES: "The most addresses are in use. Stop one first.",
  TOO_MANY_KEYS: "The most keys that can work at the same time are in use. Withdraw one first.",
  SUBSCRIPTION_SUSPENDED: "The subscription is paused, so no new work can start.",
  SUBSCRIPTION_NOT_STARTED: "The subscription waits for its first payment, so no work can start yet.",
  SUBSCRIPTION_ENDED: "The subscription has ended, so no new work can start. Ask the platform team for a new subscription, or for permission to work without one for a while.",
  SUBSCRIPTION_MISSING: "There is no subscription, so no new paid work can start. Ask the platform team to start one, or to allow work without one for a while. Everything that exists can still be read and exported.",
  NO_EXCEPTION: "No permission to work without a subscription is in force for this client.",
  SUBSCRIPTION_EXISTS: "This client has a subscription already.",
  SUBSCRIPTION_DECIDES_PLAN: "This client has a subscription. Change its plan under Clients and credits.",
  PLAN_KIND_NOT_INCLUDED: "The plan does not include this kind of content.",
  PLAN_PLATFORM_NOT_INCLUDED: "The plan does not include this platform.",
  RESERVATION_REVOKED: "What was reserved for this order was given back, so it was not sent.",
  ORDER_STARTED: "This order went out, or nobody knows whether it did. Its amount stays reserved until the provider's records settle it.",
  PLAN_WITHOUT_TERMS: "This plan has no terms yet. Enter them under Prices and plans.",
  CREDIT_PRICE_UNKNOWN: "Nobody decided yet how many credits this kind of content uses.",
  PRICE_NOT_DECIDED: "A price is missing. Enter it under Prices and plans.",
  NOT_ENOUGH_CREDITS: "There are not enough free credits.",
  CREDITS_REFUSED: "The credits could not be held for this piece.",
  WEIGHTS_NOT_ONE: "The parts must add up to exactly 1.",
  LEGAL_HOLD: "A legal hold forbids the deletion.",
  NOTHING_TO_HOLD: "Everything of this client is erased already. Nothing is left to hold.",
  ALREADY_BEGUN: "The deletion has begun already and cannot be taken back.",
  ALREADY_RUNNING: "Somebody is carrying out this deletion right now.",
  FILES_NOT_REACHED: "Files of this client are on record, but the place they are stored in shows none of them. Try again later.",
  FILES_IN_USE: "The records are erased, but some files are in use. Carry it out again later.",
  NOTHING_MISSING: "Every place that should hold files of this client shows some. Nothing is lost as a whole.",
  CLIENT_NOT_ARCHIVED: "Archive the client first.",
  STILL_WAITING: "The waiting period is not over.",
  NOT_APPROVED: "Nobody approved this deletion yet.",
  DATA_NOT_CLASSIFIED: "For some records it is not decided whether they are erased, so nothing was erased.",
  FILES_ELSEWHERE: "Some files also lie in the external media store, which is switched off. Switch it on, then delete again.",
  MEDIA_STORE_NOT_REACHED: "The external media store did not confirm the deletion of all files, so this client is not deleted yet. Try again.",
  CONFIRMATION_DIFFERS: "The typed name is not the one of this client.",
  ALREADY_ISSUED: "An issued document never changes. Write a credit note instead.",
  ALREADY_DECIDED: "Somebody decided this already.",
  FX_EXISTS: "There is a rate for this moment already.",
  APPLICATION_EXISTS: "We have an application with this address already.",
  TOO_MANY_APPLICATIONS: "There are many applications at the moment. Please try again tomorrow.",
  CLIENT_ONLY: "This page belongs to a client.",
});
