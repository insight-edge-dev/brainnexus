/** Mission 45 (T07, UI 11): figures of Google about own sites and keywords, and selections exported from the Client Studio. */
import type { SearchAskIn, SearchFigureList, SearchFileIn, SearchRegisterIn, SearchView, ClientSelectionView } from "../contracts/generated";
import { intentKey, qs, registerErrorText } from "./multiclient-client";
import { sandboxGet, sandboxPost } from "./sandbox-client";

const key = () => intentKey("figures");

export const searchApi = {
  view: (brand_id: string, tenant_id: string | null) => sandboxGet<SearchView>(`search-figures${qs({ brand_id, tenant_id: tenant_id ?? undefined })}`),
  figures: (id: string, tenant_id: string | null) => sandboxGet<SearchFigureList>(`search-figures/${encodeURIComponent(id)}${qs({ tenant_id: tenant_id ?? undefined })}`),
  register: (body: SearchRegisterIn) => sandboxPost<SearchView>("search-figures", body, key()),
  decide: (id: string, confirm: boolean, note: string) => sandboxPost<SearchView>(`search-figures/${encodeURIComponent(id)}/decision`, { confirm, note }, key()),
  upload: (id: string, body: SearchFileIn) => sandboxPost<SearchView>(`search-figures/${encodeURIComponent(id)}/files`, body, key()),
  removeFile: (id: string, run: string) => sandboxPost<SearchView>(`search-figures/${encodeURIComponent(id)}/files/${encodeURIComponent(run)}/remove`, {}, key()),
  ask: (id: string, body: SearchAskIn) => sandboxPost<SearchView>(`search-figures/${encodeURIComponent(id)}/requests`, body, key()),
};

export const clientSelectionApi = {
  view: (tenant_id: string | null) => sandboxGet<ClientSelectionView>(`client-studio/selections${qs({ tenant_id: tenant_id ?? undefined })}`),
  add: (text: string) => sandboxPost<ClientSelectionView>("client-studio/selections", { text }, key()),
  decide: (id: string, accept: boolean, note: string) => sandboxPost<ClientSelectionView>(`client-studio/selections/${encodeURIComponent(id)}/decision`, { accept, note }, key()),
};

export const figureName = (k: string) => (k === "ctr" ? "Click rate" : k === "seo" ? "Search basics" : (k.charAt(0).toUpperCase() + k.slice(1)).replaceAll("_", " "));

/** A figure as Google gave it. Something it did not give is "not reported", never zero. */
export function figureText(v: unknown): string {
  if (v === null || v === undefined || v === "") return "not reported";
  if (typeof v === "number") return v.toLocaleString("en-IN", { maximumFractionDigits: 3 });
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (Array.isArray(v)) return v.map(figureText).join(", ") || "none";
  if (typeof v === "object") return Object.entries(v).map(([k, x]) => `${figureName(k)} ${figureText(x)}`).join(", ") || "none";
  return String(v);
}

const NOT_DONE = "This could not be done.";
registerErrorText(
  Object.fromEntries(
    ["ALREADY_CONNECTED", "ALREADY_DECIDED", "RIGHT_WITHDRAWN", "RIGHT_ENDED", "RIGHT_NOT_CONFIRMED", "CONNECTOR_OFF", "WAIT", "STILL_FRESH", "QUOTA_USED", "FILE_KNOWN", "FILE_TOO_LARGE", "FILE_TOO_LONG", "DATE_WRONG",
      "PAGES_MISSING", "TERMS_MISSING", "PRICE_LIST_MISSING", "PRICE_LIST_BROKEN", "OTHER_PRICE_LIST", "RECEIPT_CONFLICT", "RECEIPT_CHANGED", "RECEIPT_NOT_READABLE", "RECEIPT_TOO_LARGE", "NOTHING_SELECTED"].map((c) => [c, NOT_DONE]),
  ),
);
