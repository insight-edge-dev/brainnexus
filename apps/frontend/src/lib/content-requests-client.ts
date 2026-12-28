/** Mission 43: content requests (GET/POST /sandbox/v1/content/requests). The backend decides who may ask and answer. */
import type { ClientContentRequest, ClientContentRequestIn, ClientContentRequestList, ContentRequestFromSignal, PaidOffer } from "../contracts/generated";
import { intentKey, qs, seg } from "./multiclient-client";
import { sandboxGet, sandboxPost } from "./sandbox-client";

export type { ClientContentRequest, ClientContentRequestIn, ClientContentRequestList };
export type RequestState = ClientContentRequest["state"];
export const REQUEST_STATES: readonly RequestState[] = ["SUBMITTED", "ACCEPTED", "DECLINED", "CANCELLED"];
export const REQUEST_STATE_LABEL: Record<RequestState, string> = { SUBMITTED: "Waiting for an answer", ACCEPTED: "Accepted", DECLINED: "Declined", CANCELLED: "Withdrawn" };
export const REQUEST_FORMATS: readonly [ClientContentRequest["format"], string][] = [
  ["shorts", "YouTube Short"],
  ["longform", "YouTube long-form video"],
  ["whatsapp", "WhatsApp post"],
  ["static", "Static creative"],
  ["carousel", "Carousel"],
];

/** Languages offered in the form (BCP 47 tags); another tag that a request carries is shown as it is. */
export const REQUEST_LANGUAGES: readonly [string, string][] = [
  ["en", "English"],
  ["hi", "Hindi"],
  ["hi-Latn", "Hinglish"],
];
export function languageLabel(tag: string | null): string {
  return tag === null ? "not reported" : (REQUEST_LANGUAGES.find(([v]) => v === tag)?.[1] ?? tag);
}

const URL = "content/requests";
export const contentRequestsApi = {
  list: (p: { tenant_id: string | null; brand_id?: string; state?: string; limit: number; offset: number }) => sandboxGet<ClientContentRequestList>(`${URL}${qs(p)}`),
  /** One key per filled-in form: sending it twice (a retry after a lost answer) creates one request. */
  submit: (body: ClientContentRequestIn, key: string) => sandboxPost<ClientContentRequest>(URL, body, key),
  /** A piece made from one approved observation: news becomes an update for the channel, a question an answer. */
  fromSignal: (body: ContentRequestFromSignal) => sandboxPost<ClientContentRequest>(`${URL}/from-signal`, body, intentKey("request-signal")),
  /** Without an automation the request becomes one ordinary production run. */
  accept: (id: string, automationId: string | null) => sandboxPost<ClientContentRequest>(`${URL}/${seg(id)}/accept`, { automation_id: automationId }, intentKey("request-accept")),
  /** The same request made for real: first what it costs at most (orders nothing), then exactly that amount confirmed. */
  paid: (id: string, topic: string) => ({
    piece: { topic },
    offer: () => sandboxPost<PaidOffer>(`${URL}/${seg(id)}/offer`, {}, intentKey("request-offer")),
    start: async ({ confirm, max_microcredits, code }: { confirm: boolean; max_microcredits: number; code?: string | null }, key: string) => {
      const r = await sandboxPost<ClientContentRequest>(`${URL}/${seg(id)}/accept`, { paid: { confirm, max_microcredits, code } }, key);
      return { run_id: (r.content_id ?? "").replace(/^pr-/, "") };
    },
  }),
  decline: (id: string, reason: string) => sandboxPost<ClientContentRequest>(`${URL}/${seg(id)}/decline`, { reason }, intentKey("request-decline")),
  cancel: (id: string) => sandboxPost<ClientContentRequest>(`${URL}/${seg(id)}/cancel`, {}, intentKey("request-cancel")),
};

export const REQUEST_ERROR_TEXT: Record<string, string> = {
  REQUEST_ANSWERED: "Someone answered this request in the meantime. Load the list again.",
  REQUEST_IN_PRODUCTION: "Production has started, or somebody is starting it now. Load the list again.",
  AUTOMATION_NOT_FOUND: "The brand of this request has no such automation. Load the page again.",
  AUTOMATION_START_UNAVAILABLE: "This server cannot start an automation for a request. Accept it as a single production.",
  SIGNAL_NOT_FOUND: "This observation is not approved any more. Load the page again.",
  SIGNAL_RAN_OUT: "What was observed ran out. Enter what is true now and have it approved again.",
  SIGNAL_ALONE: "An automation does not know this news. Accept the request as one production.",
  NOT_REQUESTER: "Only the person who asked can withdraw the request.",
  HUMAN_REQUIRED: "Content requests are made and answered by people, not by service accounts.",
};
