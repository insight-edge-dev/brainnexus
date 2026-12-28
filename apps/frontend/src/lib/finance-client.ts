/**
 * Mission 47 (PROPOSED ADR-0081; beyond RC4): countries, licences, market data and trading signals. The backend decides everything: what counts,
 * whether something may go out and what is missing. Nothing here publishes anything.
 */
import type { CountrySave, FinanceReason, FinanceRecordsOut, InstrumentSave, LicenceSave, RecordWithdraw, SignalApprove, SignalCorrect, SignalCreate, SignalRecall, SignalVersion, SourceSave, TextCheck, TextCheckOut, TradingSignal, TradingSignalList } from "../contracts/generated";
import { regionName } from "./format";
import { intentKey, qs } from "./multiclient-client";
import { sandboxGet, sandboxPost } from "./sandbox-client";

const BASE = "finance";
const seg = encodeURIComponent;
export type RecordKind = FinanceRecordsOut["kind"];

export const financeApi = {
  records: (kind: RecordKind, tenant?: string | null) => sandboxGet<FinanceRecordsOut>(`${BASE}/records/${kind}${qs({ tenant_id: tenant })}`),
  country: (code: string, body: CountrySave) => sandboxPost<FinanceRecordsOut>(`${BASE}/countries/${seg(code)}`, body, intentKey("finance-country")),
  source: (key: string, body: SourceSave) => sandboxPost<FinanceRecordsOut>(`${BASE}/sources/${seg(key)}`, body, intentKey("finance-source")),
  instrument: (key: string, body: InstrumentSave) => sandboxPost<FinanceRecordsOut>(`${BASE}/instruments/${seg(key)}`, body, intentKey("finance-instrument")),
  licence: (body: LicenceSave) => sandboxPost<FinanceRecordsOut>(`${BASE}/licences`, body, intentKey("finance-licence")),
  withdraw: (body: RecordWithdraw) => sandboxPost<FinanceRecordsOut>(`${BASE}/withdraw`, body, intentKey("finance-withdraw")),
  checkText: (body: TextCheck) => sandboxPost<TextCheckOut>(`${BASE}/check-text`, body, intentKey("finance-text")),
  signals: (brand: string) => sandboxGet<TradingSignalList>(`${BASE}/signals${qs({ brand_id: brand })}`),
  create: (body: SignalCreate) => sandboxPost<TradingSignal>(`${BASE}/signals`, body, intentKey("signal")),
  check: (id: string, body: SignalVersion) => sandboxPost<TradingSignal>(`${BASE}/signals/${seg(id)}/check`, body, intentKey("signal-check")),
  approve: (id: string, body: SignalApprove) => sandboxPost<TradingSignal>(`${BASE}/signals/${seg(id)}/approve`, body, intentKey("signal-approve")),
  correct: (id: string, body: SignalCorrect) => sandboxPost<TradingSignal>(`${BASE}/signals/${seg(id)}/correct`, body, intentKey("signal-correct")),
  recall: (id: string, body: SignalRecall) => sandboxPost<TradingSignal>(`${BASE}/signals/${seg(id)}/recall`, body, intentKey("signal-recall")),
};

export const KINDS = [
  ["education", "Education"], ["market_news", "Market news"], ["market_analysis", "Market analysis"], ["technical_analysis", "Technical analysis"], ["commentary", "General commentary"],
  ["recommendation", "Buy or sell recommendations"], ["trading_signal", "Trading signals"], ["promotion", "Financial promotions"],
] as const;
export type FinanceKind = (typeof KINDS)[number][0];
export const ALWAYS_LICENSED: readonly string[] = ["recommendation", "trading_signal", "promotion"];

const NAMES: Record<string, string> = { forex: "Currencies", equities: "Shares", indices: "Indices", commodities: "Commodities", crypto: "Crypto", derivatives: "Futures and options", binary_options: "Binary options", bonds: "Bonds", funds: "Funds" };
export const instrumentName = (key: string): string => NAMES[key] ?? key.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
export const WHO: Record<FinanceReason["who"], string> = { owner: "the account owner", platform: "the platform", client: "the client", writer: "whoever writes it" };
export const LANGUAGES = [["en", "English"], ["hi", "Hindi"]] as const;

/** "India: The rules of this country are not on record." */
export const reasonText = (r: FinanceReason): string => (r.country ? `${regionName(r.country)}: ${r.text}` : r.text);

/** Every country a browser knows, by its name. */
export function allCountries(): { code: string; name: string }[] {
  const names = new Intl.DisplayNames(["en"], { type: "region", fallback: "none" });
  const A = 65;
  const out: { code: string; name: string }[] = [];
  for (let i = 0; i < 26 * 26; i++) {
    const code = String.fromCharCode(A + Math.floor(i / 26), A + (i % 26));
    const name = ["EU", "EZ", "UN", "XA", "XB", "ZZ", "QO"].includes(code) ? undefined : names.of(code);
    if (name) out.push({ code, name });
  }
  return out.sort((a, b) => a.name.localeCompare(b.name));
}
