/** The parts of a sign-in link: /session?client=<client>&brand=<brand>&next=<page of this console>. */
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
