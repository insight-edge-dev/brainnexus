/** The parts of a sign-in link: /sign-in?client=<client>&brand=<brand>&as=<person>&next=<page of this console>. */
export const CLIENT_ID = /^[a-z0-9][a-z0-9._-]{0,127}$/i;
const PAGE = /^\/(?!\/)[a-z0-9/_-]*$/i; // a page of this console and nothing else: never another site
const KEY = "bn.after-sign-in";

export function rememberNext(next: string | null): void {
  try {
    if (next && PAGE.test(next)) window.sessionStorage.setItem(KEY, next);
    else window.sessionStorage.removeItem(KEY);
  } catch {
    /* no storage: the person stays on the callback page */
  }
}

export function takeNext(): string | null {
  try {
    const next = window.sessionStorage.getItem(KEY);
    window.sessionStorage.removeItem(KEY);
    return next && PAGE.test(next) ? next : null;
  } catch {
    return null;
  }
}

const ASKED = "bn.sign-in-asked";

/** Which client this sign-in asks for, so that a refusal can say it. */
export function askedFor(client: string, brand: string | null): void {
  try {
    window.sessionStorage.setItem(ASKED, brand ? `${client} / ${brand}` : client);
  } catch {
    /* no storage: the refusal names no client */
  }
}

export function takeAsked(): string | null {
  try {
    const v = window.sessionStorage.getItem(ASKED);
    window.sessionStorage.removeItem(ASKED);
    return v;
  } catch {
    return null;
  }
}

const LAST = "bn.last-client";

/** The client this browser signed in to last: only fills the sign-in form. */
export function lastClient(): string {
  try {
    const v = window.localStorage.getItem(LAST) ?? "";
    return CLIENT_ID.test(v) ? v : "";
  } catch {
    return "";
  }
}

export function rememberClient(client: string): void {
  try {
    if (CLIENT_ID.test(client)) window.localStorage.setItem(LAST, client);
  } catch {
    /* no storage: the person types it again */
  }
}

/* An invitation link: /invitation#client=<client>&token=<token>. The part after # never reaches a server or its log. */
const TOKEN = /^bninv1\.[A-Za-z0-9._-]{8,190}$/;
const INVITED = "bn.invitation";
export interface Invitation {
  client: string;
  token: string;
}

export function invitationLink(origin: string, i: Invitation): string {
  return `${origin}/invitation#${new URLSearchParams({ client: i.client, token: i.token }).toString()}`;
}

export function readInvitation(hash: string): Invitation | null {
  const q = new URLSearchParams(hash.replace(/^#/, ""));
  const client = q.get("client") ?? "";
  const token = q.get("token") ?? "";
  return CLIENT_ID.test(client) && TOKEN.test(token) ? { client, token } : null;
}

/** Kept in this tab only while the person is at the identity provider. */
export function keepInvitation(i: Invitation | null): void {
  try {
    if (i) window.sessionStorage.setItem(INVITED, JSON.stringify(i));
    else window.sessionStorage.removeItem(INVITED);
  } catch {
    /* no storage: the callback then says that nothing was started */
  }
}

export function takeInvitation(): Invitation | null {
  try {
    const v = JSON.parse(window.sessionStorage.getItem(INVITED) ?? "null") as Invitation | null;
    window.sessionStorage.removeItem(INVITED);
    return v && CLIENT_ID.test(v.client) && TOKEN.test(v.token) ? v : null;
  } catch {
    return null;
  }
}
