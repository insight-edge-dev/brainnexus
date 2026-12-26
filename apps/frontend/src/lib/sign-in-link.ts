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
